"""Shop state-machine tests with synthetic frames; no capture or game input."""

import time
import unittest
from unittest.mock import Mock, patch

from ok import Box
from ok.task.exceptions import TaskDisabledException

from src.tasks.DailyTask import DailyTask
from src.tasks.ShopRewardMixin import ShopRewardMixin
from src.tasks.PopupRecoveryMixin import PopupRecoveryMixin


def word(text, x=0.5, y=0.3):
    return Box(int(x * 1000) - 50, int(y * 1000) - 12, 100, 24, name=text)


def frame(*boxes):
    return {"boxes": [word(box) if isinstance(box, str) else box for box in boxes]}


def gift_page(*boxes):
    return frame(word("品质甄选", 0.12, 0.1), word("周期礼包", 0.4, 0.08),
                 word("限时礼包", 0.7, 0.08), *boxes)


def confirmation(item="每日补给箱", price="合计：0", *extra):
    return frame(word(item, 0.5, 0.3), word(price, 0.5, 0.65),
                 word("取消", 0.35, 0.75), word("购买", 0.65, 0.75), *extra)


def reward():
    return frame(word("获得道具", 0.5, 0.2), word("点击空白处关闭", 0.5, 0.9))


class ShopFrames(ShopRewardMixin, PopupRecoveryMixin):
    width = height = 1000

    def __init__(self, screens, *, wishlist=False):
        self.screens = screens
        self.index = 0
        self.refreshes = 0
        self.actions = []
        self.config = {"商店心愿单购买": wishlist}
        self.info_set = Mock()
        self.log_error = Mock()
        self.screenshot = Mock()
        self.sleep = Mock()
        self.ensure_main = Mock()
        self.is_adb = Mock(return_value=False)

    @property
    def current(self):
        return self.screens[min(self.index, len(self.screens) - 1)]

    def next_frame(self):
        self.refreshes += 1
        return self.current

    def ocr(self, *, frame):
        if frame is not self.current:
            raise AssertionError("OCR must use the current fresh frame")
        return frame["boxes"]

    def click(self, box, **_):
        self.actions.append(box.name)
        self.index += 1

    def send_key(self, key, **_):
        self.actions.append("key:" + key)
        self.index += 1

    def scroll_relative(self, x, y, count):
        self.actions.append(f"scroll:{count}")
        self.index += 1

    def claim(self, item="每日补给箱"):
        return self._shop_claim_free_gift(item, r"(周期礼包|常驻礼包)", time.monotonic() + 30)


for method in ("shopping", "buy_others", "_daily_step_failed"):
    setattr(ShopFrames, method, getattr(DailyTask, method))


def claim_screens(dialog=None, ending=None):
    return [gift_page(), gift_page("每日补给箱", word("免费", 0.5, 0.65)),
            dialog if dialog is not None else confirmation(), reward(),
            ending if ending is not None else gift_page()]


class TestFreeGift(unittest.TestCase):
    def test_verified_zero_total_reward_and_shop_return_complete(self):
        flow = ShopFrames(claim_screens())
        self.assertIs(flow.claim(), True)
        self.assertEqual(flow.actions, ["周期礼包", "每日补给箱", "购买", "点击空白处关闭"])
        self.assertGreaterEqual(flow.refreshes, len(flow.actions) + 1)

    def test_explicit_checkout_free_total_is_supported(self):
        for price in ("总价：免费", "合计0元", "需支付：0.00", "合 计 ： 0"):
            with self.subTest(price=price):
                flow = ShopFrames(claim_screens(confirmation(price=price)))
                self.assertIs(flow.claim(), True)
                self.assertIn("购买", flow.actions)

    def test_bare_free_price_or_unknown_icon_zero_is_not_authorization(self):
        for price in ("免费", "0", "免费礼包", "价格：0", "数量：0", "￥0", "0元", ""):
            with self.subTest(price=price):
                flow = ShopFrames(claim_screens(confirmation(price=price)))
                self.assertIs(flow.claim(), False)
                self.assertNotIn("购买", flow.actions)

    def test_free_on_list_is_not_reused_for_current_confirmation(self):
        flow = ShopFrames(claim_screens(confirmation(price="总价：680")))
        self.assertIs(flow.claim(), False)
        self.assertEqual(flow.actions, ["周期礼包", "每日补给箱"])

    def test_current_paid_price_conflicts_with_free_and_blocks_purchase(self):
        for price in ("总价：1", "合计：0.01", "价格：680", "￥6", "$5"):
            with self.subTest(price=price):
                flow = ShopFrames(claim_screens(confirmation("每日补给箱", "合计：0", word(price, 0.5, 0.6))))
                self.assertIs(flow.claim(), False)
                self.assertNotIn("购买", flow.actions)

    def test_wrong_product_is_not_confirmed(self):
        flow = ShopFrames(claim_screens(confirmation(item="其他礼包")))
        self.assertIs(flow.claim(), False)
        self.assertNotIn("购买", flow.actions)

    def test_background_product_name_does_not_match_dialog_region(self):
        flow = ShopFrames(claim_screens(confirmation("其他礼包", "合计：0", word("每日补给箱", 0.1, 0.3))))
        self.assertIs(flow.claim(), False)
        self.assertNotIn("购买", flow.actions)

    def test_background_free_word_and_target_card_do_not_authorize_wrong_dialog(self):
        flow = ShopFrames(claim_screens(confirmation("其他礼包", "免费", word("每日补给箱", 0.4, 0.3))))
        self.assertIs(flow.claim(), False)
        self.assertNotIn("购买", flow.actions)

    def test_zero_total_does_not_associate_background_target_with_wrong_product(self):
        flow = ShopFrames(claim_screens(confirmation("其他礼包", "合计：0", word("每日补给箱", .4, .3))))
        self.assertIs(flow.claim(), False)
        self.assertNotIn("购买", flow.actions)
        self.assertNotIn("点击空白处关闭", flow.actions)

    def test_background_named_completion_does_not_validate_another_gift_dialog(self):
        flow = ShopFrames(claim_screens(confirmation("其他礼包", "合计：0",
                                                    word("每日补给箱已领取", .4, .3))))
        self.assertIs(flow.claim(), False)
        self.assertNotIn("购买", flow.actions)
        self.assertNotIn("取消", flow.actions)

    def test_zero_total_outside_dialog_is_not_authorization(self):
        flow = ShopFrames(claim_screens(confirmation("每日补给箱", "0", word("合计：0", 0.95, 0.65))))
        self.assertIs(flow.claim(), False)
        self.assertNotIn("购买", flow.actions)

    def test_duplicate_confirm_buttons_fail_closed(self):
        flow = ShopFrames(claim_screens(confirmation("每日补给箱", "合计：0", word("确认", 0.55, 0.7))))
        self.assertIs(flow.claim(), False)
        self.assertNotIn("购买", flow.actions)
        self.assertNotIn("确认", flow.actions)

    def test_known_paid_upsell_is_cancelled_without_buying(self):
        flow = ShopFrames(claim_screens(confirmation(item="每日晶条礼包", price="合计：6")))
        self.assertIs(flow.claim(), False)
        self.assertEqual(flow.actions, ["周期礼包", "每日补给箱", "取消"])

    def test_missing_reward_is_failure_even_after_purchase_click(self):
        screens = claim_screens()
        screens[3] = gift_page()
        flow = ShopFrames(screens)
        self.assertIs(flow.claim(), False)
        self.assertEqual(flow.actions.count("购买"), 1)

    def test_generic_close_prompt_does_not_prove_reward(self):
        screens = claim_screens()
        screens[3] = frame(word("点击空白处关闭", 0.5, 0.9))
        flow = ShopFrames(screens)
        self.assertIs(flow.claim(), False)
        self.assertNotIn("点击空白处关闭", flow.actions)

    def test_reward_without_return_to_shop_is_failure(self):
        flow = ShopFrames(claim_screens(ending=frame("未知页面")))
        self.assertIs(flow.claim(), False)

    def test_background_tabs_with_confirm_and_cancel_are_not_return_to_shop(self):
        flow = ShopFrames(claim_screens(ending=gift_page(word("确认", 0.65, 0.75), word("取消", 0.35, 0.75))))
        self.assertIs(flow.claim(), False)

    def test_reward_overlay_does_not_expose_background_gift_list(self):
        flow = ShopFrames([gift_page(*reward()["boxes"])])
        self.assertIs(flow._shop_returned_to_gifts(r"周期礼包", time.monotonic() + 10), False)
        self.assertEqual(flow.actions, [])

    def test_named_completion_behind_reward_is_not_list_completion(self):
        flow = ShopFrames([gift_page(), gift_page("每日补给箱已领取", *reward()["boxes"])])
        self.assertIs(flow.claim(), False)
        self.assertEqual(flow.actions, ["周期礼包"])

    def test_paid_upsell_after_reward_is_cancelled_then_shop_verified(self):
        flow = ShopFrames(claim_screens(ending=confirmation("每日晶条礼包", "合计：6")) + [gift_page()])
        self.assertIs(flow.claim(), True)
        self.assertEqual(flow.actions.count("购买"), 1)
        self.assertEqual(flow.actions[-1], "取消")

    def test_upsell_without_reward_is_not_success(self):
        screens = claim_screens()
        screens[3] = confirmation("每日晶条礼包", "合计：6")
        flow = ShopFrames(screens)
        self.assertIs(flow.claim(), False)

    def test_missing_product_is_not_assumed_already_claimed(self):
        flow = ShopFrames([gift_page(), gift_page("其他礼包已领取")])
        self.assertIs(flow.claim(), False)
        self.assertEqual(flow.actions, ["周期礼包"])

    def test_already_claimed_must_name_current_product_on_verified_page(self):
        flow = ShopFrames([gift_page(), gift_page("每日补给箱已领取")])
        self.assertIs(flow.claim(), True)
        self.assertEqual(flow.actions, ["周期礼包"])

    def test_generic_already_claimed_on_list_does_not_prove_current_product(self):
        flow = ShopFrames([gift_page(), gift_page("已领取")])
        self.assertIs(flow.claim(), False)

    def test_repeated_reward_screen_never_repeats_purchase_and_bounds_closes(self):
        flow = ShopFrames(claim_screens(ending=reward()))
        self.assertIs(flow.claim(), False)
        self.assertEqual(flow.actions.count("购买"), 1)
        self.assertEqual(flow.actions.count("点击空白处关闭"), 4)
        self.assertLessEqual(flow.refreshes, 27)

    def test_expired_deadline_causes_no_capture_or_click(self):
        flow = ShopFrames([gift_page()])
        self.assertFalse(flow._shop_click("周期礼包", time.monotonic() - 1))
        self.assertEqual(flow.refreshes, 0)
        self.assertEqual(flow.actions, [])

    def test_slow_ocr_cannot_click_after_deadline(self):
        flow = ShopFrames([gift_page()])
        with patch("src.tasks.ShopRewardMixin.time.monotonic", side_effect=[0, 2]):
            self.assertFalse(flow._shop_click("周期礼包", 1))
        self.assertEqual(flow.actions, [])

    def test_null_capture_does_not_ocr_previous_frame(self):
        flow = ShopFrames([gift_page()])
        flow.next_frame = Mock(return_value=None)
        flow.ocr = Mock(side_effect=AssertionError("stale frame read"))
        self.assertFalse(flow._shop_click("周期礼包", time.monotonic() + 10))
        flow.ocr.assert_not_called()
        self.assertEqual(flow.next_frame.call_count, 8)

    def test_task_cancellation_propagates(self):
        for method in ("next_frame", "ocr", "click", "sleep"):
            with self.subTest(method=method):
                flow = ShopFrames([gift_page() if method != "sleep" else frame("未知页面")])
                cancelled = TaskDisabledException()
                setattr(flow, method, Mock(side_effect=cancelled))
                with self.assertRaises(TaskDisabledException) as raised:
                    flow._shop_click("周期礼包", time.monotonic() + 10)
                self.assertIs(raised.exception, cancelled)


class TestWishlist(unittest.TestCase):
    def test_disabled_switch_performs_no_actions(self):
        flow = ShopFrames([frame()])
        self.assertIs(flow.buy_others(), True)
        self.assertEqual(flow.actions, [])
        self.assertEqual(flow.refreshes, 0)

    def test_arbitrary_buy_button_is_not_wishlist_entry(self):
        for button in ("购买", "一键购买", "最大"):
            with self.subTest(button=button):
                flow = ShopFrames([frame("易物所"), frame(word("家具商店", 0.1, 0.3)),
                                   frame(word("家具商店", 0.5, 0.15), word(button, 0.8, 0.85))], wishlist=True)
                self.assertIs(flow.buy_others(), False)
                self.assertEqual(flow.actions, ["易物所", "家具商店"])

    def test_unknown_currency_confirmation_is_preserved_without_purchase(self):
        flow = ShopFrames([frame("易物所"), frame(word("家具商店", 0.1, 0.3)),
                           frame(word("家具商店", 0.5, 0.15), word("心愿单购买", 0.8, 0.85)),
                           frame(word("心愿单", 0.5, 0.2), word("100", 0.5, 0.65), word("购买", 0.65, 0.75))],
                          wishlist=True)
        self.assertIs(flow.buy_others(), False)
        self.assertEqual(flow.actions, ["易物所", "家具商店", "心愿单购买"])
        flow.screenshot.assert_called()

    def test_sidebar_label_does_not_validate_current_store(self):
        flow = ShopFrames([frame("易物所"), frame(word("家具商店", 0.1, 0.3)),
                           frame(word("家具商店", 0.1, 0.3), word("班组商店", 0.5, 0.15),
                                 word("心愿单为空", 0.5, 0.5))], wishlist=True)
        self.assertIs(flow.buy_others(), False)

    def test_all_six_explicit_empty_lists_complete_without_purchases(self):
        stores = ["家具商店", "班组商店", "调度商店", "讯段交易", "心智统合", "人形堆栈"]
        screens = [frame("易物所"), frame(word(stores[0], 0.1, 0.3))]
        for index, store in enumerate(stores):
            boxes = [word(store, 0.5, 0.15), word("心愿单为空", 0.5, 0.5)]
            if index + 1 < len(stores):
                boxes.append(word(stores[index + 1], 0.1, 0.3))
            screens.append(frame(*boxes))
        flow = ShopFrames(screens, wishlist=True)
        self.assertIs(flow.buy_others(), True)
        self.assertEqual(flow.actions, ["易物所"] + stores)


class TestShopping(unittest.TestCase):
    def test_free_only_entry_never_uses_legacy_wishlist_even_if_enabled(self):
        flow = ShopFrames([frame(), frame(word("品质甄选", 0.12, 0.1)), gift_page(),
                           gift_page("每日补给箱"), confirmation(), reward(), gift_page(),
                           gift_page("每周补给箱"), confirmation("每周补给箱"), reward(), gift_page()],
                          wishlist=True)
        flow.buy_others = Mock(side_effect=AssertionError('Free gifts cannot enter wishlist'))
        self.assertIs(flow.collect_free_shop_gifts(), True)
        self.assertEqual(flow.actions.count("购买"), 2)
        flow.buy_others.assert_not_called()

    def test_only_selected_gift_is_opened_and_verified(self):
        for daily, weekly, item in ((True, False, '每日补给箱'), (False, True, '每周补给箱')):
            with self.subTest(item=item):
                flow = ShopFrames([frame(), frame(word("品质甄选", .12, .1)), gift_page(),
                                   gift_page(item), confirmation(item), reward(), gift_page()])
                self.assertIs(flow.collect_free_shop_gifts(daily=daily, weekly=weekly), True)
                self.assertEqual(flow.actions.count('购买'), 1)
                self.assertNotIn('每周补给箱' if daily else '每日补给箱', flow.actions)

    def test_free_only_entry_rejects_paid_confirmation_and_stops_remaining_gifts(self):
        flow = ShopFrames([frame(), frame(word("品质甄选", .12, .1)), gift_page(),
                           gift_page('每日补给箱'), confirmation(price='合计：680')], wishlist=True)
        self.assertIs(flow.collect_free_shop_gifts(), False)
        self.assertNotIn('购买', flow.actions)
        self.assertNotIn('限时礼包', flow.actions)
        self.assertNotIn('易物所', flow.actions)

    def test_free_only_entry_with_no_gifts_never_opens_shop(self):
        flow = ShopFrames([frame()], wishlist=True)
        self.assertIs(flow.collect_free_shop_gifts(daily=False, weekly=False), True)
        self.assertEqual(flow.actions, [])
        flow.ensure_main.assert_not_called()

    def test_both_gifts_and_disabled_wishlist_report_actual_success(self):
        flow = ShopFrames([frame(), frame(word("品质甄选", 0.12, 0.1)), gift_page(),
                           gift_page("每日补给箱"), confirmation(), reward(), gift_page(),
                           gift_page("每周补给箱"), confirmation("每周补给箱"), reward(), gift_page()])
        self.assertIs(flow.shopping(), True)
        self.assertEqual(flow.actions.count("购买"), 2)
        self.assertNotIn("易物所", flow.actions)
        self.assertEqual(flow.ensure_main.call_count, 2)

    def test_gift_failure_does_not_continue_to_wishlist_or_report_success(self):
        flow = ShopFrames([frame(), frame(word("品质甄选", 0.12, 0.1)), gift_page(),
                           gift_page("每日补给箱"), confirmation(price="合计：680")], wishlist=True)
        self.assertIs(flow.shopping(), False)
        self.assertNotIn("购买", flow.actions)
        self.assertNotIn("限时礼包", flow.actions)
        self.assertNotIn("易物所", flow.actions)
        self.assertEqual(flow.ensure_main.call_count, 1)

    def test_wishlist_failure_propagates_to_combined_step(self):
        flow = ShopFrames([frame(), frame(word("品质甄选", 0.12, 0.1)), gift_page()], wishlist=True)
        flow._shop_claim_free_gift = Mock(return_value=True)
        flow.buy_others = Mock(return_value=False)
        self.assertIs(flow.shopping(), False)
        flow.buy_others.assert_called_once()
        self.assertEqual(flow.ensure_main.call_count, 1)


if __name__ == "__main__":
    unittest.main()
