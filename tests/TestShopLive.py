"""Recorded PC shop OCR geometry plus adversarial variants; no game input.

Source: local 3838x2133 captures inspect-124424/124548/124638/125152.png,
2026-09-27. Coordinates below are normalized OCR box centres and sizes, so
regressions do not depend on ignored build screenshots or the Maa checkout.
"""

import time
import unittest
from unittest.mock import Mock

import numpy as np
from ok import Box
from ok.task.exceptions import TaskDisabledException
from TestShopFlow import ShopFrames, confirmation, frame, reward, word

from src.tasks.PopupRecoveryMixin import PopupRecoveryMixin


def recorded(text, x, y, width, height):
    return Box((x - width / 2) * 1000, (y - height / 2) * 1000,
               width * 1000, height * 1000, name=text)


def live_page(*boxes):
    return frame(recorded('品质甄选', .0714, .3547, .0594, .0333),
                 recorded('臻品礼包', .3718, .1306, .0542, .0333),
                 recorded('周期礼包', .6464, .1306, .0532, .0333),
                 recorded('常驻礼包', .7837, .1306, .0532, .0333), *boxes)


def featured_contract(*extra):
    # 2026-12-16, 1918 x 1053. Both lines were classified as buttons.
    return frame(recorded('精品推荐', .069, .162, .057, .033),
                 recorded('品质甄选', .069, .355, .057, .033),
                 recorded('晶钥合约・月「丰壤」', .281, .605, .218, .048),
                 recorded('40天活动期间首次购买可获得丰壤的馈赠', .289, .768, .230, .031),
                 recorded('本次购买不受合约时长上限影响', .251, .895, .154, .019),
                 recorded('￥30', .433, .944, .033, .035), *extra)


def live_dialog():
    return live_page(
        recorded('每日补给箱', .2234, .1681, .0696, .0314),
        recorded('每日晶条礼包', .3697, .1681, .0834, .0314),
        recorded('每日补给箱', .3911, .2719, .0907, .0441),
        recorded('免费', .7916, .2738, .0375, .0403),
        recorded('16小时', .2168, .2794, .0542, .0253),
        recorded('当前进度：36/42', .4005, .3218, .0969, .0258),
        recorded('内含各种实用物资的惊喜盲盒，试试今的运气吧!', .4854, .3565, .2751, .0295),
        recorded('每日登录免费领取一份随机奖励，有概率获得访问许可、坍塌晶条等奖励，累计21天',
                 .5760, .3805, .4583, .0295),
        recorded('必得访问许可*1；累计42天必得基原信息核*1，并重置进度。', .5115, .4062, .3314, .0295),
        recorded('日限购1/1', .2547, .4827, .0508, .0239),
        recorded('取消', .3895, .7703, .0313, .0328),
        recorded('O', .5485, .7700, .0156, .0258),
        recorded('购买', .6308, .7703, .0323, .0328),
        recorded('月礼包', .2038, .8446, .0386, .0202))


def live_claim_screens(dialog=None):
    return [live_page(), live_page(recorded('每日补给箱', .237, .4081, .0717, .037),
                                   recorded('免费', .237, .4559, .030, .0333)),
            live_dialog() if dialog is None else dialog, reward(), live_page()]


def weekly_sold_out():
    return live_page(recorded('周限购0', .237, .5230, .0466, .0314),
                     recorded('周周乐补给箱', .238, .5541, .0821, .0309),
                     recorded('已售罄', .2375, .6020, .0456, .0384),
                     recorded('成长补给箱', .2375, .2904, .0727, .0370),
                     recorded('￥98', .2370, .3373, .0300, .0277),
                     recorded('风潮新装礼盒', .5318, .8842, .0844, .0366),
                     recorded('已售罄', .5318, .9311, .0469, .0384))


class FinishFrames(ShopFrames):
    """Fresh frames progress independently of input, including animations."""

    def next_frame(self):
        self.index = min(self.refreshes, len(self.screens) - 1)
        self.refreshes += 1
        return self.current

    def click(self, box, **_):
        self.actions.append(box.name)

    def finish(self):
        return self._shop_finish_free_claim('每日补给箱', r'(周期礼包|常驻礼包)', time.monotonic() + 30)


class NoticeShopFrames(FinishFrames):
    def __init__(self, screens):
        super().__init__(screens)
        self.popup_inputs = []

    def click(self, target, *args, **kwargs):
        if args:
            self.popup_inputs.append(('blank', self.index, target, args[0], kwargs['after_sleep']))
        else:
            super().click(target, **kwargs)

    def back(self, **kwargs):
        self.popup_inputs.append(('esc', self.index, kwargs['after_sleep']))


class TestShopNotices(unittest.TestCase):
    @staticmethod
    def home_page():
        return frame(word('巡录', .56, .94), word('编队', .62, .94), word('委托', .73, .94))

    def test_delayed_notices_hide_tabs_and_share_budget_across_fresh_reads(self):
        notice = live_page(word('系统公告', .5, .2))
        flow = NoticeShopFrames([notice, notice, live_page(), notice, live_page()])
        deadline = time.monotonic() + 30
        self.assertTrue(flow._shop_click_gift_tab(r'(周期礼包|常驻礼包)', deadline))
        self.assertEqual(flow.actions, ['周期礼包'])
        self.assertEqual(flow.index, 2)
        self.assertEqual(len(list(flow._shop_frames(deadline, limit=1))), 1)
        self.assertEqual(flow._shop_notice_attempts, 3)
        clicks = PopupRecoveryMixin.popup_blank_clicks
        self.assertEqual([action[1] for action in flow.popup_inputs], [0] * clicks + [1] * clicks + [3] * clicks)
        self.assertTrue(all(action[2:] == (.995, .005, .08) for action in flow.popup_inputs))

    def test_notice_budget_exhaustion_and_cancel_never_reach_purchase_controls(self):
        notice = live_page(word('游戏公告', .5, .2), word('购买', .65, .75))
        limit = PopupRecoveryMixin.popup_recovery_limit
        flow = NoticeShopFrames([notice] * 2 + [live_page()] + [notice] * (limit - 1))
        deadline = time.monotonic() + 30
        self.assertTrue(flow._shop_click_gift_tab(r'(周期礼包|常驻礼包)', deadline))
        self.assertFalse(flow._shop_click('购买', deadline))
        self.assertEqual(flow._shop_notice_attempts, limit)
        self.assertEqual(flow.actions, ['周期礼包'])
        self.assertEqual(sum(action[0] == 'blank' for action in flow.popup_inputs),
                         PopupRecoveryMixin.popup_blank_rounds * PopupRecoveryMixin.popup_blank_clicks)
        self.assertEqual(sum(action[0] == 'esc' for action in flow.popup_inputs),
                         limit - PopupRecoveryMixin.popup_blank_rounds)
        for method in ('click', 'back'):
            with self.subTest(cancel=method):
                flow = NoticeShopFrames([notice])
                cancelled = TaskDisabledException()
                setattr(flow, method, Mock(side_effect=cancelled))
                with self.assertRaises(TaskDisabledException) as raised:
                    flow._shop_click('购买', time.monotonic() + 30)
                self.assertIs(raised.exception, cancelled)
                self.assertEqual(flow.actions, [])

    def test_notice_escape_restores_gift_page_and_never_repeats_an_issued_purchase(self):
        notice = frame(word('系统公告', .5, .2))
        notices = [notice] * (PopupRecoveryMixin.popup_blank_rounds + 1)
        card = live_page(word('每日补给箱', .24, .41))
        landing = frame(word('品质甄选', .07, .35))
        prefix = [live_page(), card]
        cases = (
            ('before_purchase', prefix + notices + [self.home_page(), landing, live_page(), card,
                                                    live_dialog(), reward(), live_page(), live_page()],
             ['周期礼包', '每日补给箱', 'key:e', '品质甄选', '周期礼包', '每日补给箱', '购买', '点击空白处关闭']),
            ('after_purchase', prefix + [live_dialog()] + notices + [self.home_page(), landing, live_page(),
                                 live_page(word('每日补给箱已领取', .24, .41))],
             ['周期礼包', '每日补给箱', '购买', 'key:e', '品质甄选', '周期礼包']),
        )
        for stage, screens, expected in cases:
            with self.subTest(stage=stage):
                flow = NoticeShopFrames(screens)
                self.assertIs(flow.claim(), True)
                self.assertEqual(flow.actions, expected)
                self.assertEqual(flow._shop_reentries, 1)
        exit_popup = frame(word('是否退出游戏？'), word('确认', .65, .75), word('取消', .35, .75))
        flow = NoticeShopFrames([exit_popup, reward(), live_page()])
        self.assertIs(flow.finish(), True)
        self.assertEqual(flow.actions, ['取消', '点击空白处关闭'])

    def test_shop_reentry_has_shared_limit_and_cancel_stops_before_navigation(self):
        notice = frame(word('系统公告', .5, .2))
        landing = frame(word('品质甄选', .07, .35))
        screens = ([notice] * PopupRecoveryMixin.popup_blank_rounds
                   + [notice, self.home_page(), landing, live_page()] * 4)
        flow = NoticeShopFrames(screens)
        self.assertEqual(list(flow._shop_frames(time.monotonic() + 30, limit=1,
                                               tabs=r'(周期礼包|常驻礼包)')), [])
        self.assertEqual(flow.actions, ['key:e', '品质甄选', '周期礼包'] * 3)
        self.assertEqual(flow._shop_reentries, 3)
        self.assertLess(flow.refreshes, 22)
        flow = NoticeShopFrames([notice] * (PopupRecoveryMixin.popup_blank_rounds + 1) + [self.home_page()])
        cancelled = TaskDisabledException()
        flow.send_key = Mock(side_effect=cancelled)
        with self.assertRaises(TaskDisabledException) as caught:
            list(flow._shop_frames(time.monotonic() + 30, tabs=r'(周期礼包|常驻礼包)'))
        self.assertIs(caught.exception, cancelled)
        self.assertEqual(flow.actions, [])
        flow.screenshot.assert_not_called()


class TestShopRewardFinish(unittest.TestCase):
    def test_box_reward_followed_by_contents_closes_both_then_confirms_list(self):
        contents = frame(*reward()['boxes'], word('800', .5, .535))
        flow = FinishFrames([reward(), frame(), frame(), contents, frame(), live_page()])
        self.assertTrue(flow.finish())
        self.assertEqual(flow.actions, ['点击空白处关闭', 'key:esc', '点击空白处关闭'])
        self.assertEqual(flow.refreshes, 7)

    def test_transient_list_does_not_finish_before_second_reward(self):
        flow = FinishFrames([reward(), live_page(), frame(), reward(), live_page()])
        self.assertTrue(flow.finish())
        self.assertEqual(flow.actions, ['点击空白处关闭', '点击空白处关闭'])
        self.assertEqual(flow.refreshes, 6)

    def test_old_single_reward_flow_still_requires_stable_return(self):
        flow = FinishFrames([reward(), live_page(), frame(), live_page()])
        self.assertTrue(flow.finish())
        self.assertEqual(flow.actions, ['点击空白处关闭'])
        self.assertEqual(flow.refreshes, 5)

    def test_null_animation_frames_do_not_reuse_prior_ocr(self):
        flow = FinishFrames([reward(), None, None, reward(), live_page()])
        self.assertTrue(flow.finish())
        self.assertEqual(flow.actions, ['点击空白处关闭', '点击空白处关闭'])

    def test_reward_without_close_uses_escape_then_handles_next_reward(self):
        flow = FinishFrames([frame('获得道具'), reward(), live_page()])
        self.assertTrue(flow.finish())
        self.assertEqual(flow.actions, ['key:esc', '点击空白处关闭'])

    def test_list_without_observed_reward_is_not_success(self):
        flow = FinishFrames([live_page()])
        self.assertFalse(flow.finish())
        self.assertEqual(flow.actions, [])

    def test_unknown_screen_after_reward_never_reports_success(self):
        flow = FinishFrames([reward(), frame('未知页面')])
        self.assertFalse(flow.finish())
        self.assertEqual(flow.actions, ['点击空白处关闭', 'key:esc', 'key:esc'])

    def test_generic_or_ambiguous_popup_never_clicks(self):
        for screen in (frame(word('点击空白处关闭', .5, .9)),
                       frame(*reward()['boxes'], word('获得奖励', .4, .2))):
            with self.subTest(screen=screen):
                flow = FinishFrames([screen])
                self.assertFalse(flow.finish())
                self.assertEqual(flow.actions, [])

    def test_reward_escape_shares_four_close_attempt_limit(self):
        flow = FinishFrames([reward(), frame('获得道具')])
        self.assertFalse(flow.finish())
        self.assertEqual(flow.actions, ['点击空白处关闭'] + ['key:esc'] * 3)

    def test_unknown_frames_before_reward_never_send_escape(self):
        flow = FinishFrames([frame('未知页面')])
        self.assertFalse(flow.finish())
        self.assertEqual(flow.actions, [])

    def test_escape_cancellation_propagates_in_both_recovery_paths(self):
        for screens in ([frame('获得道具')], [reward(), frame(), frame()]):
            with self.subTest(screens=screens):
                flow = FinishFrames(screens)
                cancelled = TaskDisabledException()
                flow.send_key = Mock(side_effect=cancelled)
                with self.assertRaises(TaskDisabledException) as raised:
                    flow.finish()
                self.assertIs(raised.exception, cancelled)
                flow.send_key.assert_called_once_with('esc', after_sleep=0.5)

    def test_close_retries_are_bounded_even_if_popup_never_changes(self):
        flow = FinishFrames([reward()])
        self.assertFalse(flow.finish())
        self.assertEqual(flow.actions, ['点击空白处关闭'] * 4)
        self.assertEqual(flow.refreshes, 24)

    def test_reward_and_upsell_transitions_cancel_paid_offer_only_once(self):
        paid = confirmation('每日晶条礼包', '合计：6')
        flow = FinishFrames([reward(), frame(), reward(), paid, paid, frame(), live_page()])
        self.assertTrue(flow.finish())
        self.assertEqual(flow.actions, ['点击空白处关闭', '点击空白处关闭', '取消'])

    def test_lost_cancel_is_retried_after_two_fresh_offer_frames(self):
        paid = frame(recorded('每日晶条礼包', .370, .168, .083, .031),
                     recorded('每日晶条礼包', .399, .272, .103, .044),
                     word('￥6', .79, .274), word('取消', .389, .77), word('购买', .631, .77))
        flow = FinishFrames([reward(), paid, paid, paid, live_page(), live_page()])
        self.assertTrue(flow.finish())
        self.assertEqual(flow.actions, ['点击空白处关闭', '取消', '取消'])

    def test_stuck_upsell_has_bounded_cancel_retries_and_no_purchase(self):
        flow = FinishFrames([reward(), confirmation('每日晶条礼包', '合计：6')])
        self.assertFalse(flow.finish())
        self.assertEqual(flow.actions, ['点击空白处关闭', '取消', '取消', '取消'])
        self.assertLess(flow.refreshes, 10)

    def test_cancel_retry_requires_new_matching_button_on_the_left(self):
        paid = confirmation('每日晶条礼包', '合计：6')
        other = frame(word('每日晶条礼包'), word('购买', .39, .77), word('取消', .63, .77))
        flow = FinishFrames([reward(), paid, paid, other, other, live_page()])
        self.assertTrue(flow.finish())
        self.assertEqual(flow.actions, ['点击空白处关闭', '取消'])

    def test_upsell_without_reward_or_unknown_paid_dialog_does_not_complete(self):
        for screens in ([confirmation('每日晶条礼包', '合计：6'), live_page()],
                        [reward(), confirmation('其他礼包', '合计：6')]):
            with self.subTest(screens=screens):
                flow = FinishFrames(screens)
                self.assertFalse(flow.finish())
                self.assertNotIn('购买', flow.actions)
                self.assertNotIn('确认', flow.actions)
                self.assertLessEqual(flow.actions.count('取消'), 1)

    def test_upsell_with_ambiguous_cancel_is_not_clicked(self):
        paid = confirmation('每日晶条礼包', '合计：6', word('取消', .4, .7))
        flow = FinishFrames([reward(), paid])
        self.assertFalse(flow.finish())
        self.assertEqual(flow.actions, ['点击空白处关闭'])

    def test_finish_cancellation_propagates_without_more_input(self):
        for method in ('next_frame', 'ocr', 'click', 'sleep'):
            with self.subTest(method=method):
                flow = FinishFrames([reward()])
                cancelled = TaskDisabledException()
                setattr(flow, method, Mock(side_effect=cancelled))
                with self.assertRaises(TaskDisabledException) as raised:
                    flow.finish()
                self.assertIs(raised.exception, cancelled)
                self.assertEqual(flow.actions, [] if method != 'sleep' else ['点击空白处关闭'])


class TestObservedShop(unittest.TestCase):
    @staticmethod
    def paid_offer():
        # 2026-12-14 10:01:21, normalised from a 1918x1053 capture.
        return live_page(word('惠享物资箱·三日', .412, .273), word('￥30', .786, .273),
                         word('取消', .390, .771), word('购买', .629, .771))

    @staticmethod
    def daily_list(price='免费'):
        # 10:01:43, the catalogue is still visible after opening the card.
        return live_page(word('每日礼包', .206, .184), word('日限购1', .234, .377),
                         word('每日补给箱', .234, .410), word(price, .234, .456),
                         word('好运礼箱α', .38, .410), word('￥1', .38, .456),
                         word('每周礼包', .206, .508), word('特惠周礼盒', .234, .74))

    def test_three_day_promotion_cancel_only_then_verify_tab(self):
        flow = FinishFrames([self.paid_offer(), *live_claim_screens(), live_page()])
        self.assertTrue(flow.claim())
        self.assertEqual(flow.actions, ['取消', '周期礼包', '每日补给箱', '购买', '点击空白处关闭'])
        flow = FinishFrames([self.paid_offer()])
        self.assertFalse(flow.claim())
        self.assertEqual(flow.actions, ['取消', '取消'])

    def test_partial_or_ambiguous_offer_never_clicks_background(self):
        for extra in (word('取消', .40, .77), word('确认', .67, .77),
                      word('获得道具'), word('￥30', .78, .27)):
            offer = self.paid_offer()
            offer['boxes'].append(extra)
            flow = FinishFrames([offer])
            self.assertFalse(flow.claim())
            self.assertEqual(flow.actions, [])

    def test_unchanged_list_reopens_free_card_only_after_two_frames(self):
        for stale, expected in ((1, 1), (2, 2)):
            flow = FinishFrames([live_page()] + [self.daily_list()] * (stale + 1)
                                + [live_dialog(), reward(), live_page(), live_page()])
            self.assertTrue(flow.claim())
            self.assertEqual(flow.actions.count('每日补给箱'), expected)
            self.assertEqual(flow.actions.count('购买'), 1)

    def test_reopen_requires_matching_free_price_and_is_bounded(self):
        for price, attempts in (('免费', 3), ('￥30', 1), ('', 1)):
            flow = FinishFrames([live_page(), self.daily_list(), self.daily_list(price)])
            self.assertFalse(flow.claim())
            self.assertEqual(flow.actions, ['周期礼包'] + ['每日补给箱'] * attempts)
        flow = FinishFrames([live_page(), self.daily_list(), self.daily_list(),
                             self.daily_list(), self.paid_offer()])
        self.assertFalse(flow.claim())
        self.assertNotIn('购买', flow.actions)

    def test_weekly_tab_lost_does_not_skip_from_periodic_list(self):
        flow = FinishFrames([live_page(), self.daily_list(), self.daily_list(), weekly_sold_out()])
        self.assertTrue(flow._shop_claim_free_gift('每周补给箱', ('臻品礼包',), time.monotonic() + 10))
        self.assertEqual(flow.actions, ['臻品礼包', '臻品礼包'])
        flow = FinishFrames([live_page(), self.daily_list()])
        self.assertFalse(flow._shop_claim_free_gift('每周补给箱', ('臻品礼包',), time.monotonic() + 10))
        self.assertEqual(flow.actions, ['臻品礼包'] * 3)

    def test_notice_reentry_without_pass_requires_full_remaining_bar(self):
        bar = [word('编队', .62, .94), word('活动', .67, .94),
               word('委托', .73, .94), word('班组', .78, .94)]
        for labels in (bar, bar[:-1]):
            flow = NoticeShopFrames([frame(*labels)])
            flow._shop_reentry = {'steps': set(), 'counted': False}
            flow._shop_reentries = 0
            self.assertEqual(flow._shop_reenter_after_popup(labels, time.monotonic() + 10, None, None),
                             labels == bar)
            self.assertEqual(flow.actions, ['key:e'] if labels == bar else [])

    def test_daily_tab_click_lost_on_featured_gifts_retries_in_place(self):
        featured = live_page(word('阶梯礼包', .21, .18), word('主题精选', .21, .51),
                             word('好运礼袋·一', .24, .41))
        flow = FinishFrames([live_page(), featured, featured, *live_claim_screens()[1:]])
        self.assertTrue(flow.claim())
        self.assertEqual(flow.actions, ['周期礼包', '周期礼包', '每日补给箱', '购买', '点击空白处关闭'])

    def test_featured_page_never_confirms_daily_claim(self):
        featured = live_page(word('主题精选', .21, .51))
        flow = FinishFrames([live_page(), featured])
        self.assertFalse(flow.claim())
        self.assertEqual(flow.actions, ['周期礼包'] * 3)

    def test_lost_tab_click_on_novice_products_retries_only_the_tab(self):
        novice = live_page(word('新手礼包', .22, .13), word('启航心智自选礼箱', .36, .36),
                           word('启航基核补给箱', .50, .36), word('￥18', .50, .40))
        flow = FinishFrames([novice, novice, novice, *live_claim_screens()[1:]])
        self.assertTrue(flow.claim())
        self.assertEqual(flow.actions, ['周期礼包', '周期礼包', '每日补给箱', '购买', '点击空白处关闭'])
        flow = FinishFrames([novice])
        self.assertFalse(flow._shop_claim_free_gift('每周补给箱', ('臻品礼包',), time.monotonic() + 10))
        self.assertEqual(flow.actions, ['臻品礼包'] * 3)

    def test_wrong_selected_underline_overrides_stale_products_and_sold_out_labels(self):
        for item in ('每日补给箱', '每日补给箱已售罄', '其他商品'):
            screen = live_page(word('新手礼包', .22, .13), word(item, .24, .41))
            flow = FinishFrames([screen])
            flow.frame = np.zeros((1000, 1000, 3), np.uint8)
            flow.frame[151:156, 162:282] = (28, 108, 242)
            self.assertFalse(flow.claim())
            self.assertEqual(flow.actions, ['周期礼包'] * 3)
            self.assertIn('未确认切页', flow.log_error.call_args.args[0])

    def test_recorded_daily_free_dialog_ignores_unselected_paid_tab(self):
        flow = ShopFrames(live_claim_screens())
        self.assertTrue(flow.claim())
        self.assertEqual(flow.actions, ['周期礼包', '每日补给箱', '购买', '点击空白处关闭'])

    def test_current_sidebar_position_is_reachable(self):
        flow = ShopFrames([frame(), live_page(), *live_claim_screens()])
        self.assertTrue(flow.collect_free_shop_gifts(daily=True, weekly=False))
        self.assertEqual(flow.actions[:3], ['key:e', '品质甄选', '周期礼包'])

    def test_contract_description_does_not_hide_the_quality_sidebar_on_entry_or_retry(self):
        flow = ShopFrames([frame(), featured_contract(), featured_contract(), *live_claim_screens()])
        self.assertTrue(flow.collect_free_shop_gifts(daily=True, weekly=False))
        self.assertEqual(flow.actions, ['key:e', '品质甄选', '品质甄选', '周期礼包',
                                        '每日补给箱', '购买', '点击空白处关闭'])

    def test_contract_copy_cannot_mask_an_overlay_or_authorize_payment(self):
        for extra in (confirmation()['boxes'], reward()['boxes'], [word('【购买】', .63, .77)],
                      [word('确认购买', .31, .77)], [word('取消', .35, .77)]):
            with self.subTest(labels=[box.name for box in extra]):
                flow = ShopFrames([frame(), featured_contract(*extra)])
                self.assertFalse(flow.collect_free_shop_gifts(daily=True, weekly=False))
                self.assertEqual(flow.actions, ['key:e'])
        flow = ShopFrames([frame(), featured_contract(), *live_claim_screens(confirmation(price='合计：30'))])
        self.assertFalse(flow.collect_free_shop_gifts(daily=True, weekly=False))
        self.assertEqual(flow.actions, ['key:e', '品质甄选', '周期礼包', '每日补给箱'])

    def test_lost_first_quality_click_retries_sidebar_then_completes_gift(self):
        class LostFirstClick(ShopFrames):
            def click(self, box, **kwargs):
                if box.name == '品质甄选' and '品质甄选' not in self.actions:
                    self.actions.append(box.name)  # input lost; screen does not advance
                    return
                super().click(box, **kwargs)

        home = frame(recorded('品质甄选', .0704, .3540, .0594, .0333),
                     word('精品推荐', .07, .16))
        flow = LostFirstClick([frame(), home, *live_claim_screens()])
        self.assertTrue(flow.collect_free_shop_gifts(daily=True, weekly=False))
        self.assertEqual(flow.actions[:4], ['key:e', '品质甄选', '品质甄选', '周期礼包'])
        self.assertEqual(flow.actions.count('购买'), 1)
        self.assertEqual(flow.actions.count('key:e'), 1)

    def test_quality_retry_is_bounded_without_reopening_shop_or_buying(self):
        home = frame(word('品质甄选', .07, .354), word('精品推荐', .07, .16))
        flow = ShopFrames([frame(), home])
        self.assertFalse(flow.collect_free_shop_gifts(daily=True, weekly=False))
        self.assertEqual(flow.actions, ['key:e'] + ['品质甄选'] * 4)

    def test_quality_retry_never_uses_background_sidebar_under_modal(self):
        for modal in (confirmation(), reward(), live_dialog()):
            with self.subTest(modal=modal):
                screen = frame(word('品质甄选', .07, .354), *modal['boxes'])
                flow = ShopFrames([screen])
                self.assertFalse(flow._shop_click_gift_tab(r'(周期礼包|常驻礼包)', time.monotonic() + 10))
                self.assertEqual(flow.actions, [])

    def test_both_daily_tabs_select_current_periodic_tab(self):
        flow = ShopFrames([live_page()])
        self.assertTrue(flow._shop_click_gift_tab(r'(周期礼包|常驻礼包)', time.monotonic() + 10))
        self.assertEqual(flow.actions, ['周期礼包'])
        self.assertTrue(flow._shop_is_gift_list(live_page()['boxes'], r'(周期礼包|常驻礼包)'))

    def test_older_daily_and_weekly_tab_labels_remain_supported(self):
        for tabs, name in ((r'(周期礼包|常驻礼包)', '常驻礼包'), (r'(臻品礼包|限时礼包)', '限时礼包')):
            with self.subTest(name=name):
                flow = ShopFrames([frame(word(name, .6, .1))])
                self.assertTrue(flow._shop_click_gift_tab(tabs, time.monotonic() + 10))
                self.assertEqual(flow.actions, [name])

    def test_duplicate_preferred_tab_does_not_fall_back(self):
        flow = ShopFrames([live_page(word('周期礼包', .5, .1))])
        self.assertFalse(flow._shop_click_gift_tab(r'(周期礼包|常驻礼包)', time.monotonic() + 10))
        self.assertEqual(flow.actions, [])

    def test_each_missing_piece_of_observed_dialog_blocks_purchase(self):
        for name in ('免费', '日限购1/1', '购买', '取消', '每日补给箱'):
            with self.subTest(name=name):
                dialog = live_dialog()
                dialog['boxes'] = [b for b in dialog['boxes'] if b.name != name or b.y < 200]
                flow = ShopFrames(live_claim_screens(dialog))
                self.assertFalse(flow.claim())
                self.assertNotIn('购买', flow.actions)

    def test_free_word_requires_same_heading_row_and_right_hand_price_column(self):
        for x, y in ((.79, .34), (.24, .456), (.55, .274)):
            with self.subTest(x=x, y=y):
                dialog = live_dialog()
                dialog['boxes'] = [b for b in dialog['boxes'] if b.name != '免费']
                dialog['boxes'].append(recorded('免费', x, y, .038, .040))
                flow = ShopFrames(live_claim_screens(dialog))
                self.assertFalse(flow.claim())
                self.assertNotIn('购买', flow.actions)

    def test_changed_or_ambiguous_limit_is_not_free_authorization(self):
        for state in ('日限购0/1', '日限购1', '周限购1/1', '日限购1/2'):
            with self.subTest(state=state):
                dialog = live_dialog()
                next(b for b in dialog['boxes'] if b.name == '日限购1/1').name = state
                flow = ShopFrames(live_claim_screens(dialog))
                self.assertFalse(flow.claim())
                self.assertNotIn('购买', flow.actions)

    def test_wrong_large_product_cannot_use_background_daily_name(self):
        for wrong in ('每日晶条礼包', '其他礼包', '每周补给箱'):
            with self.subTest(wrong=wrong):
                dialog = live_dialog()
                next(b for b in dialog['boxes'] if b.name == '每日补给箱' and b.y > 200).name = wrong
                dialog['boxes'].append(word('每日补给箱', .4, .65))
                flow = ShopFrames(live_claim_screens(dialog))
                self.assertFalse(flow.claim())
                self.assertNotIn('购买', flow.actions)

    def test_duplicate_title_free_limit_or_control_is_rejected(self):
        for name in ('每日补给箱', '免费', '日限购1/1', '购买', '取消'):
            with self.subTest(name=name):
                dialog = live_dialog()
                box = next(b for b in dialog['boxes'] if b.name == name and b.y > 200)
                dialog['boxes'].append(Box(box.x + 2, box.y + 1, box.width, box.height, name=name))
                flow = ShopFrames(live_claim_screens(dialog))
                self.assertFalse(flow.claim())
                self.assertNotIn('购买', flow.actions)

    def test_additional_paid_price_inside_body_blocks_purchase(self):
        for price in ('￥6', '总价：680', '合计：0.01', '价格：6', '6元', '6信用币', '6坍塌晶条'):
            with self.subTest(price=price):
                dialog = live_dialog()
                dialog['boxes'].append(word(price, .75, .6))
                flow = ShopFrames(live_claim_screens(dialog))
                self.assertFalse(flow.claim())
                self.assertNotIn('购买', flow.actions)

    def test_numeric_price_next_to_free_is_ambiguous(self):
        dialog = live_dialog()
        dialog['boxes'].append(word('6', .79, .30))
        flow = ShopFrames(live_claim_screens(dialog))
        self.assertFalse(flow.claim())
        self.assertNotIn('购买', flow.actions)

    def test_incomplete_observed_layout_cannot_fall_through_to_zero_total(self):
        dialog = live_dialog()
        dialog['boxes'] = [b for b in dialog['boxes'] if b.name != '日限购1/1']
        dialog['boxes'].append(word('合计：0', .5, .65))
        flow = ShopFrames(live_claim_screens(dialog))
        self.assertFalse(flow.claim())
        self.assertNotIn('购买', flow.actions)

    def test_paid_tab_on_returned_list_is_not_an_upsell_dialog(self):
        screens = live_claim_screens()
        screens[-1] = live_page(recorded('每日晶条礼包', .3697, .1681, .0834, .0314))
        flow = ShopFrames(screens)
        self.assertTrue(flow.claim())
        self.assertNotIn('取消', flow.actions)

    def test_recorded_weekly_alias_and_matching_sold_out_card_skip_purchase(self):
        flow = ShopFrames([live_page(), weekly_sold_out()])
        self.assertTrue(flow._shop_claim_free_gift('每周补给箱', r'(臻品礼包|限时礼包)', time.monotonic() + 10))
        self.assertEqual(flow.actions, ['臻品礼包'])

    def test_sold_out_status_of_another_card_cannot_complete_weekly_gift(self):
        for name in ('周限购0', '已售罄'):
            with self.subTest(name=name):
                page = weekly_sold_out()
                target = next(b for b in page['boxes'] if b.name == name)
                target.x += 147  # next product column
                flow = ShopFrames([live_page(), page, frame('未确认页面')])
                self.assertFalse(flow._shop_claim_free_gift('每周补给箱', r'(臻品礼包|限时礼包)', time.monotonic() + 10))
                self.assertNotIn('购买', flow.actions)

    def test_missing_weekly_box_on_initial_list_is_skipped_without_scrolling(self):
        flow = ShopFrames([live_page()])
        self.assertTrue(flow._shop_claim_free_gift('每周补给箱', r'(臻品礼包|限时礼包)', time.monotonic() + 10))
        self.assertEqual(flow.actions, ['臻品礼包'])
        self.assertEqual(flow.refreshes, 3)  # Tab, then two fresh list observations.
        flow.info_set.assert_any_call('每周免费礼包', '首屏未发现周周乐补给箱，已跳过')
        flow.log_error.assert_not_called()

    def test_available_weekly_box_is_selected_on_first_page(self):
        for item in ('周周乐补给箱', '每周补给箱'):
            with self.subTest(item=item):
                flow = ShopFrames([live_page(), live_page(word(item, .24, .40)),
                                   confirmation(item), reward(), live_page()])
                self.assertTrue(flow._shop_claim_free_gift('每周补给箱', r'(臻品礼包|限时礼包)', time.monotonic() + 10))
                self.assertEqual(flow.actions, ['臻品礼包', item, '购买', '点击空白处关闭'])

    def test_weekly_box_arriving_after_one_loading_frame_is_not_skipped(self):
        item = '周周乐补给箱'
        flow = FinishFrames([live_page(), live_page(), live_page(word(item, .24, .40)),
                             confirmation(item), reward(), live_page(), live_page()])
        self.assertTrue(flow._shop_claim_free_gift('每周补给箱', r'(臻品礼包|限时礼包)', time.monotonic() + 10))
        self.assertEqual(flow.actions, ['臻品礼包', item, '购买', '点击空白处关闭'])

    def test_ambiguous_weekly_cards_are_not_treated_as_absent(self):
        page = live_page(word('周周乐补给箱', .24, .40), word('周周乐补给箱', .54, .40))
        flow = ShopFrames([live_page(), page])
        self.assertFalse(flow._shop_claim_free_gift('每周补给箱', r'(臻品礼包|限时礼包)', time.monotonic() + 10))
        self.assertEqual(flow.actions, ['臻品礼包'])

    def test_explicit_named_weekly_sold_out_status_still_completes(self):
        flow = ShopFrames([live_page(), live_page('周周乐补给箱已售罄')])
        self.assertTrue(flow._shop_claim_free_gift('每周补给箱', r'(臻品礼包|限时礼包)', time.monotonic() + 10))
        self.assertEqual(flow.actions, ['臻品礼包'])

    def test_weekly_search_never_scrolls_unknown_or_dialog_frames(self):
        for screen in (frame('未知页面'), live_dialog(), live_page(*reward()['boxes'])):
            with self.subTest(screen=screen):
                flow = ShopFrames([live_page(), screen])
                self.assertFalse(flow._shop_claim_free_gift('每周补给箱', r'(臻品礼包|限时礼包)', time.monotonic() + 10))
                self.assertEqual(flow.actions, ['臻品礼包'])

    def test_weekly_list_cancellation_propagates_before_skipping(self):
        flow = ShopFrames([live_page()])
        cancelled = TaskDisabledException()
        flow.sleep = Mock(side_effect=cancelled)
        with self.assertRaises(TaskDisabledException) as raised:
            flow._shop_claim_free_gift('每周补给箱', r'(臻品礼包|限时礼包)', time.monotonic() + 10)
        self.assertIs(raised.exception, cancelled)


if __name__ == '__main__':
    unittest.main()
