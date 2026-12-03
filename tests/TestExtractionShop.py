"""贸易站价格、数量、确认框与分页的回归测试，不发送真实游戏输入。"""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

import cv2
import numpy as np

from src.tasks.extraction_shop import (
    ExtractionShopMixin,
    cart_position,
    detail_state,
    exhausted_tail,
    free_candidates,
    free_confirmation,
    grid_scroll_pixels,
    in_region,
    purchase_button_state,
    purchase_tab_active,
    scrollbar_at_bottom,
    scrollbar_at_top,
    trade_page,
)

WIDTH, HEIGHT = 1707, 1067


def box(text, x, y, width=0.04, height=0.02, confidence=0.99):
    return SimpleNamespace(
        name=text,
        x=int(x * WIDTH),
        y=int(y * HEIGHT),
        width=int(width * WIDTH),
        height=int(height * HEIGHT),
        confidence=confidence,
    )


def headers():
    return [
        box("贸易站 / 贸易", 0.06, 0.025, 0.12),
        *[box(s, x, 0.035) for s, x in zip(("购买", "出售", "交换"), (0.67, 0.79, 0.90), strict=True)],
    ]


def details(price="0", total="3816/0", stock=2, quantity=1, sold=False):
    return [
        *headers(),
        box(price, 0.777, 0.15, 0.012),
        box(f"库存{stock}", 0.935, 0.235, 0.035),
        box(f"数量 {quantity}", 0.844, 0.808, 0.06),
        box(total, 0.763, 0.94, 0.046),
        box("补货中" if sold else "购买", 0.90, 0.94),
    ]


def confirmation(cost="0", currency="空白密钥"):
    return [
        box("提示", 0.48, 0.30),
        box("是否确认花费", 0.39, 0.466, 0.09),
        box(cost + currency, 0.48, 0.466, 0.08),
        box("进行购买", 0.56, 0.466, 0.06),
        box("取消", 0.44, 0.67),
        box("确认", 0.62, 0.67),
    ]


class TradeScreen(ExtractionShopMixin):
    """模拟游戏实际发生页面变化，而不是把点击函数的返回值当作成功。"""

    def __init__(self, popup=True, cost="0", max_works=True, purchase_works=True):
        self.width, self.height = WIDTH, HEIGHT
        self.page = 0
        self.selected = False
        self.sold = False
        self.modal = False
        self.popup = popup
        self.cost = cost
        self.max_works = max_works
        self.purchase_works = purchase_works
        self.card_price = "0"
        self.total_after_max = "3816/0"
        self.quantity = 1
        self.clicks = []
        self.scrolls = []
        self.frames = 0
        self.frame = np.zeros((HEIGHT, WIDTH, 3), dtype=np.uint8)
        self.frame[round(HEIGHT * 0.02) : round(HEIGHT * 0.07), round(WIDTH * 0.632) : round(WIDTH * 0.743)] = (
            50,
            90,
            250,
        )
        self.frame[round(HEIGHT * 0.93) : round(HEIGHT * 0.97), round(WIDTH * 0.84) : round(WIDTH * 0.97)] = (
            50,
            90,
            250,
        )
        self.grid_top, self.grid_bottom = round(HEIGHT * 0.13), round(HEIGHT * 0.885)
        self.grid_left, self.grid_right = round(WIDTH * 0.075), round(WIDTH * 0.685)
        grid_height = self.grid_bottom - self.grid_top
        grid_width = self.grid_right - self.grid_left
        sample = cv2.imread(str(Path(__file__).resolve().parent / "fixtures/extraction_shop/terminal-grid.jpg"))
        sample = cv2.resize(sample, (grid_width, grid_height))
        self.content = np.concatenate((sample, sample[-350:]), axis=0)
        page_one_offset = round((0.217 - 0.13) / (0.71 - 0.13) * grid_height)
        price_y = page_one_offset + round(HEIGHT * 0.50) - self.grid_top
        self.content[price_y : price_y + round(HEIGHT * 0.03), : round(WIDTH * 0.145)] = 69
        self._set_scrollbar()
        self.info_set = Mock()
        self.log_info = Mock()
        self.log_warning = Mock()
        self.screenshot = Mock()
        self.ensure_main = Mock()

    def next_frame(self):
        self.frames += 1

    def _extraction_foreground(self, operation):
        return operation()

    def box_of_screen(self, *bounds):
        return bounds

    def ocr(self, *, box=None, frame=None, threshold=0.5):
        data = self._extraction_read()
        if box is not None:
            data = in_region(data, self.width, self.height, box)
        return [b for b in data if b.confidence >= threshold]

    def sleep(self, *args):
        pass

    def wait_until(self, predicate, **kwargs):
        for _ in range(3):
            result = predicate()
            if result:
                return result
        return None

    def _extraction_read(self):
        self.next_frame()
        if self.modal:
            return confirmation(self.cost)
        data = (
            details(
                total=self.total_after_max if self.quantity == 2 else "3816/0",
                stock=0 if self.sold else 2,
                quantity=self.quantity,
                sold=self.sold,
            )
            if self.selected
            else headers()
        )
        data += [box(f"第{self.page}页商品", 0.10, 0.24, 0.12)]
        if self.page == 1 and not self.sold:
            data.append(box(self.card_price, 0.15, 0.50, 0.02))
        else:
            data.append(box("补货中" if self.sold else "450", 0.15, 0.50))
        return data

    def click(self, target, y=None, **kwargs):
        if y is not None:
            self.clicks.append("max")
            if self.max_works:
                self.quantity = 2
            return
        name = target.name
        self.clicks.append(name)
        if name == self.card_price:
            self.selected = True
        elif name == "购买":
            if self.popup:
                self.modal = True
            elif self.purchase_works:
                self.sold = True
        elif name == "确认":
            self.modal = False
            if self.purchase_works:
                self.sold = True
        elif name == "取消":
            self.modal = False

    def _extraction_scroll(self, x, y, count, after_scroll=None):
        self.scrolls.append(count)
        self.page = 0 if count > 0 else min(2, self.page + 1)
        self._set_scrollbar()
        return after_scroll() if after_scroll else None

    def _set_scrollbar(self):
        start, end = ((0.13, 0.71), (0.217, 0.797), (0.305, 0.883))[self.page]
        grid_height = self.grid_bottom - self.grid_top
        offset = round((start - 0.13) / (0.71 - 0.13) * grid_height)
        self.frame[self.grid_top : self.grid_bottom, self.grid_left : self.grid_right] = self.content[
            offset : offset + grid_height
        ]
        x1, x2 = round(WIDTH * 0.734), round(WIDTH * 0.737)
        self.frame[round(HEIGHT * 0.128) : round(HEIGHT * 0.885), x1:x2] = 0
        self.frame[round(HEIGHT * start) : round(HEIGHT * end), x1:x2] = 90


class ExtractionShopTest(unittest.TestCase):
    def test_real_free_detail_uses_focused_ocr(self):
        path = Path(__file__).resolve().parent / "fixtures/extraction_shop/shop-free-detail-2560.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        screen = TradeScreen()
        screen.width, screen.height = data["width"], data["height"]
        screen.frame = cv2.resize(screen.frame, (screen.width, screen.height))
        full = [SimpleNamespace(**entry) for entry in data["full"]]
        self.assertIsNone(detail_state(full, screen.width, screen.height))
        screen.ocr = Mock(
            side_effect=lambda *, box, frame, threshold: [
                SimpleNamespace(**entry) for entry in data["crops"][str(box)] if entry["confidence"] >= threshold
            ]
        )
        state = screen._extraction_detail_from_boxes(full)
        self.assertEqual((2, 1, True), (state["stock"], state["quantity"], state["total_zero"]))
        self.assertIsNotNone(state["buy"])
        self.assertTrue(all(call.kwargs["frame"] is screen.frame for call in screen.ocr.call_args_list))

    def test_split_quantity_only_accepts_adjacent_same_line_number(self):
        data = details()
        data = [entry for entry in data if not entry.name.startswith("数量")]
        label = box("数量", 0.844, 0.808, 0.025)
        data.extend([label, box("2", 0.875, 0.808, 0.012), box("5", 0.90, 0.86)])
        self.assertEqual(2, detail_state(data, WIDTH, HEIGHT)["quantity"])
        data.append(box("3", 0.90, 0.808, 0.012))
        self.assertIsNone(detail_state(data, WIDTH, HEIGHT)["quantity"])

    def test_quantity_digit_box_can_slightly_overlap_label(self):
        data = [entry for entry in details(stock=3) if not entry.name.startswith("数量")]
        label = box("数量", 0.844, 0.808, 0.030)
        digit = box("3", 0.870, 0.808, 0.012)
        data.extend([label, digit])
        self.assertEqual(3, detail_state(data, WIDTH, HEIGHT)["quantity"])
        digit.x = label.x
        self.assertIsNone(detail_state(data, WIDTH, HEIGHT)["quantity"])

    def test_observed_exchange_variant_and_uncertain_list_zero(self):
        path = Path(__file__).resolve().parent / "fixtures/extraction_shop/shop-free-items-2560.json"
        observed = json.loads(path.read_text(encoding="utf-8"))
        boxes = [SimpleNamespace(**item) for item in observed["boxes"] if item["confidence"] >= 0.5]
        self.assertTrue(trade_page(boxes, observed["width"], observed["height"]))
        self.assertEqual(2, len(free_candidates(boxes, observed["width"], observed["height"], confidence=0.5)))
        data = headers()
        data[-1].name = "交換"
        self.assertTrue(trade_page(data, WIDTH, HEIGHT))
        candidate = box("0", 0.15, 0.50, confidence=0.59)
        self.assertEqual([candidate], free_candidates([candidate], WIDTH, HEIGHT, confidence=0.5))
        self.assertEqual([], free_candidates([box("150", 0.15, 0.50)], WIDTH, HEIGHT, confidence=0.5))
        uncertain_detail = details()
        uncertain_detail[len(headers())].confidence = 0.59
        self.assertIsNone(detail_state(uncertain_detail, WIDTH, HEIGHT))

    def test_free_price_requires_full_label_and_confidence(self):
        valid = [box(text, 0.15, 0.30 + index * 0.18) for index, text in enumerate(("0", "免费", "免費"))]
        self.assertEqual(valid, free_candidates(valid, WIDTH, HEIGHT))
        for text in ("150", "450", "1200", "库存0", "10", "0.0", "O", "0/10", "免费补货"):
            with self.subTest(text=text):
                self.assertEqual([], free_candidates([box(text, 0.15, 0.50)], WIDTH, HEIGHT))
        invalid = [box("免费", 0.15, 0.55, confidence=0.89), box("0", 0.77, 0.15), box("0", 0.15, 0.95)]
        self.assertEqual([], free_candidates(invalid, WIDTH, HEIGHT))

    def test_real_free_price_boxes_are_in_price_bars(self):
        path = Path(__file__).resolve().parent / "fixtures/extraction_shop/shop-free-items-2560.json"
        observed = json.loads(path.read_text(encoding="utf-8"))
        width, height = observed["width"], observed["height"]
        boxes = [SimpleNamespace(**entry) for entry in observed["boxes"]]
        frame = np.full((height, width, 3), 220, dtype=np.uint8)
        # 截图中 OCR 到的两件零价商品位于同一排的深灰价格栏。
        frame[700:760, round(width * 0.072) : round(width * 0.69)] = 69
        self.assertEqual(2, len(free_candidates(boxes, width, height, confidence=0.5, frame=frame)))

    def test_hat_image_zero_is_not_a_price(self):
        path = Path(__file__).resolve().parent / "fixtures/extraction_shop/paid-hat-false-zero-strip.png"
        strip = cv2.imread(str(path))
        frame = np.zeros((1600, 2560, 3), dtype=np.uint8)
        frame[590:620, 1382:1762] = strip
        fake_zero = SimpleNamespace(name="0", confidence=0.7, x=1530, y=595, width=20, height=20)
        self.assertEqual([fake_zero], free_candidates([fake_zero], 2560, 1600, confidence=0.5))
        self.assertEqual([], free_candidates([fake_zero], 2560, 1600, confidence=0.5, frame=frame))

    def test_paid_or_unavailable_status_overrules_free_price_candidate(self):
        frame = np.full((HEIGHT, WIDTH, 3), 220, dtype=np.uint8)
        frame[round(HEIGHT * 0.49) : round(HEIGHT * 0.53), round(WIDTH * 0.072) : round(WIDTH * 0.22)] = 69
        for label in ("0", "免费"):
            candidate = box(label, 0.15, 0.50, 0.02, confidence=0.7)
            self.assertEqual([candidate], free_candidates([candidate], WIDTH, HEIGHT, confidence=0.5, frame=frame))
            for text in ("150", "补货中", "未解锁"):
                with self.subTest(label=label, status=text):
                    other = box(text, 0.14, 0.50, 0.05)
                    self.assertEqual(
                        [], free_candidates([candidate, other], WIDTH, HEIGHT, confidence=0.5, frame=frame)
                    )

    def test_observed_exhausted_and_locked_rows_mark_end(self):
        path = Path(__file__).resolve().parent / "fixtures/extraction_shop/terminal-boundary-2560.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        boxes = [SimpleNamespace(**entry) for entry in data["boxes"]]
        self.assertTrue(exhausted_tail(boxes, data["width"], data["height"]))
        # 任一列缺失、单列重复或隔了一排，都不足以提前结束。
        incomplete = [b for b in boxes if not (b.name.strip() == "未解锁" and b.x > 1500)]
        self.assertFalse(exhausted_tail(incomplete, data["width"], data["height"]))
        missing_column = [b for b in boxes if not (b.name.strip() == "补货中" and 700 < b.x < 850)]
        self.assertFalse(exhausted_tail(missing_column, data["width"], data["height"]))

    def test_exhausted_tail_only_after_known_free_candidates_are_processed(self):
        path = Path(__file__).resolve().parent / "fixtures/extraction_shop/terminal-boundary-2560.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        screen = TradeScreen()
        screen.width, screen.height = data["width"], data["height"]
        screen.frame = cv2.resize(screen.frame, (screen.width, screen.height))
        rows = [SimpleNamespace(**entry) for entry in data["boxes"]]
        free = SimpleNamespace(name="0", confidence=0.8, x=336, y=304, width=80, height=39)
        rows.append(free)
        screen.frame[300:350, round(screen.width * 0.072) : round(screen.width * 0.22)] = 69
        screen._extraction_read = Mock(side_effect=[rows, rows[:-1]])
        screen._buy_extraction_free_item = Mock(return_value=True)
        with patch("src.tasks.extraction_shop.scrollbar_at_top", return_value=True):
            self.assertEqual(1, screen._scan_extraction_shop())
        screen._buy_extraction_free_item.assert_called_once_with(free)
        self.assertEqual([], screen.scrolls)

    def test_detail_requires_independent_unit_price_and_total(self):
        valid = detail_state(details(), WIDTH, HEIGHT)
        self.assertEqual((2, 1, True), (valid["stock"], valid["quantity"], valid["total_zero"]))
        self.assertIsNone(detail_state(details(price="10"), WIDTH, HEIGHT))
        for total in ("3816/10", "3816/O", "0", "3816/", "3816/100"):
            with self.subTest(total=total):
                self.assertFalse(detail_state(details(total=total), WIDTH, HEIGHT)["total_zero"])
        self.assertIsNone(detail_state(details()[1:], WIDTH, HEIGHT))
        self.assertFalse(detail_state([*details(), box("3816/50", 0.763, 0.94, 0.046)], WIDTH, HEIGHT)["total_zero"])

    def test_zero_confirmation_can_be_split_but_cannot_be_partial(self):
        self.assertTrue(free_confirmation(confirmation(), WIDTH, HEIGHT))
        for cost in ("10", "100", "O", "", "0.0"):
            with self.subTest(cost=cost):
                self.assertFalse(free_confirmation(confirmation(cost), WIDTH, HEIGHT))
        self.assertFalse(free_confirmation(confirmation(currency="坍塌晶条"), WIDTH, HEIGHT))
        boxes = confirmation()
        boxes[2].confidence = 0.7
        self.assertFalse(free_confirmation(boxes, WIDTH, HEIGHT))

    def test_purchase_selects_max_then_confirms_and_verifies_sold(self):
        screen = TradeScreen()
        self.assertTrue(screen._buy_extraction_free_item(box("0", 0.15, 0.50)))
        self.assertEqual(["0", "max", "购买", "确认"], screen.clicks)
        self.assertTrue(screen.sold)

    def test_observed_enabled_and_disabled_purchase_buttons(self):
        root = Path(__file__).resolve().parent / "fixtures/extraction_shop"
        for filename, expected in (("buy-button-enabled.png", True), ("buy-button-disabled.png", False)):
            with self.subTest(filename=filename):
                crop = cv2.imread(str(root / filename))
                image = np.zeros((1600, 2560, 3), dtype=np.uint8)
                image[1484:1562, 2096:2499] = crop
                for width, height in ((2560, 1600), (1707, 1067), (1280, 800)):
                    self.assertIs(expected, purchase_button_state(cv2.resize(image, (width, height))))
        self.assertIsNone(purchase_button_state(np.zeros((HEIGHT, WIDTH, 3), dtype=np.uint8)))

    def test_disabled_purchase_is_reported_without_clicking(self):
        screen = TradeScreen()
        screen.frame[round(HEIGHT * 0.93) : round(HEIGHT * 0.97), round(WIDTH * 0.84) : round(WIDTH * 0.97)] = 100
        self.assertEqual("blocked", screen._buy_extraction_free_item(box("0", 0.15, 0.50)))
        self.assertEqual(["0", "max"], screen.clicks)
        screen.screenshot.assert_called_once_with("extraction_shop_purchase_blocked")

    def test_lost_purchase_click_is_retried_after_rechecking(self):
        screen = TradeScreen()
        original = screen.click
        attempts = []

        def click(target, y=None, **kwargs):
            if y is None and target.name == "购买":
                attempts.append(target.name)
                if len(attempts) == 1:
                    screen.clicks.append(target.name)
                    return
            return original(target, y, **kwargs)

        screen.click = click
        self.assertTrue(screen._buy_extraction_free_item(box("0", 0.15, 0.50)))
        self.assertEqual(2, len(attempts))
        self.assertEqual(1, screen.clicks.count("确认"))

    def test_retry_stops_if_zero_price_or_max_quantity_cannot_be_reconfirmed(self):
        screen = TradeScreen(popup=False, purchase_works=False)
        original = screen._extraction_max_detail
        # 第一次核验发生在点击最大数量后。
        screen._extraction_max_detail = Mock(
            side_effect=lambda: original() if screen.clicks.count("购买") == 0 else None
        )
        self.assertFalse(screen._buy_extraction_free_item(box("0", 0.15, 0.50)))
        self.assertEqual(1, screen.clicks.count("购买"))

    def test_buy_button_turning_disabled_after_click_is_reported(self):
        screen = TradeScreen(popup=False, purchase_works=False)
        original = screen.click

        def click(target, y=None, **kwargs):
            original(target, y, **kwargs)
            if y is None and target.name == "购买":
                screen.frame[round(HEIGHT * 0.93) : round(HEIGHT * 0.97), round(WIDTH * 0.84) : round(WIDTH * 0.97)] = (
                    100
                )

        screen.click = click
        self.assertEqual("blocked", screen._buy_extraction_free_item(box("0", 0.15, 0.50)))
        self.assertEqual(1, screen.clicks.count("购买"))
        screen.screenshot.assert_called_once_with("extraction_shop_purchase_blocked")

    def test_detail_refuses_background_trade_page_when_confirmation_is_open(self):
        screen = TradeScreen()
        self.assertIsNone(screen._extraction_detail_from_boxes([*details(), *confirmation()]))

    def test_disabled_button_does_not_prevent_other_free_item_but_result_is_uncertain(self):
        screen = TradeScreen()
        first, second = box("0", 0.15, 0.50, 0.02), box("0", 0.30, 0.50, 0.02)
        y = first.y + first.height // 2
        for col in range(2):
            left = round((0.072 + 0.156 * col) * WIDTH)
            screen.frame[y - 3 : y + 4, left : left + round(0.148 * WIDTH)] = 69
        bought = []
        screen._extraction_read = Mock(side_effect=lambda: [*headers(), first] + ([] if bought else [second]))

        def buy(candidate):
            if candidate is first:
                return "blocked"
            bought.append(candidate)
            return True

        screen._buy_extraction_free_item = Mock(side_effect=buy)
        with (
            patch("src.tasks.extraction_shop.scrollbar_at_top", return_value=True),
            patch("src.tasks.extraction_shop.scrollbar_at_bottom", return_value=True),
        ):
            self.assertIsNone(screen._scan_extraction_shop())
        self.assertEqual([second], bought)
        self.assertTrue(screen._extraction_blocked)

    def test_popup_omitted_is_supported(self):
        screen = TradeScreen(popup=False)
        self.assertTrue(screen._buy_extraction_free_item(box("0", 0.15, 0.50)))
        self.assertNotIn("确认", screen.clicks)

    def test_max_click_without_quantity_change_never_buys(self):
        screen = TradeScreen(max_works=False)
        self.assertFalse(screen._buy_extraction_free_item(box("0", 0.15, 0.50)))
        self.assertEqual(["0", "max"], screen.clicks)

    def test_paid_confirmation_canceled_without_confirming(self):
        screen = TradeScreen(cost="150")
        self.assertFalse(screen._buy_extraction_free_item(box("0", 0.15, 0.50)))
        self.assertNotIn("确认", screen.clicks)
        self.assertEqual("取消", screen.clicks[-1])

    def test_unverified_purchase_is_not_success(self):
        for popup in (False, True):
            with self.subTest(popup=popup):
                screen = TradeScreen(popup=popup, purchase_works=False)
                self.assertFalse(screen._buy_extraction_free_item(box("0", 0.15, 0.50)))

    def test_scan_buys_on_second_page_and_checks_last_page(self):
        for label in ("0", "免费"):
            with self.subTest(label=label):
                screen = TradeScreen()
                screen.card_price = label
                self.assertEqual(1, screen._scan_extraction_shop())
                self.assertEqual(2, screen.page)
                self.assertTrue(screen.sold)
                self.assertEqual([label, "max", "购买", "确认"], screen.clicks)

    def test_free_card_with_nonzero_total_after_selecting_max_never_buys(self):
        screen = TradeScreen()
        screen.card_price = "免费"
        screen.total_after_max = "3816/50"
        self.assertIsNone(screen._scan_extraction_shop())
        self.assertEqual(["免费", "max"], screen.clicks)

    def test_scroll_failure_is_uncertain_instead_of_complete(self):
        screen = TradeScreen()
        screen._extraction_scroll = Mock(return_value=None)
        with patch("src.tasks.extraction_shop.scrollbar_at_bottom", return_value=False):
            self.assertIsNone(screen._scan_extraction_shop())
        self.assertEqual([], screen.clicks)

    def test_scroll_retries_when_first_wheel_has_no_effect(self):
        screen = TradeScreen()
        original = screen._extraction_scroll
        attempts = []

        def scroll(x, y, count, after_scroll=None):
            attempts.append(count)
            if len(attempts) == 1:
                return after_scroll()
            return original(x, y, count, after_scroll=after_scroll)

        screen._extraction_scroll = scroll
        self.assertTrue(screen._scroll_extraction_page(-3))
        self.assertEqual([-3, -3], attempts)
        self.assertEqual(1, screen.page)

    def test_scroll_uses_one_ocr_after_thumb_stabilizes(self):
        screen = TradeScreen()
        previous = screen._extraction_read()
        screen._extraction_read = Mock(wraps=screen._extraction_read)
        screen.ocr = Mock(return_value=headers())
        self.assertTrue(screen._scroll_extraction_page(-12, previous_boxes=previous))
        self.assertEqual([-12], screen.scrolls)
        screen._extraction_read.assert_not_called()
        screen.ocr.assert_called_once_with(frame=screen.frame, threshold=0.5)

    def test_scroll_backtracks_if_thumb_moves_more_than_half_a_viewport(self):
        screen = TradeScreen()
        previous = screen._extraction_read()
        screen.ocr = Mock(return_value=headers())
        screen.offset = 0

        def extent(_frame):
            return 10 + screen.offset, 210 + screen.offset, 1000

        def scroll(x, y, count, after_scroll=None):
            screen.scrolls.append(count)
            screen.offset -= count * 15
            return after_scroll()

        screen._extraction_scroll = scroll
        with (
            patch("src.tasks.extraction_shop.scrollbar_extent", side_effect=extent),
            patch("src.tasks.extraction_shop.grid_scroll_pixels", side_effect=lambda *_: screen.offset * 4),
        ):
            self.assertTrue(screen._scroll_extraction_page(-12, previous_boxes=previous))
        self.assertEqual([-12, 3, 3], screen.scrolls)
        self.assertEqual(90, screen.offset)
        self.assertLessEqual(screen.offset, 200 * 0.5)

    def test_no_scrollbar_never_skips_an_unverified_page(self):
        screen = TradeScreen()
        previous = screen._extraction_read()
        screen._extraction_scroll = Mock()
        with patch("src.tasks.extraction_shop.scrollbar_extent", return_value=None):
            self.assertIsNone(screen._scroll_extraction_page(-12, previous_boxes=previous))
        screen._extraction_scroll.assert_not_called()

    def test_scroll_requires_confirmed_image_overlap(self):
        screen = TradeScreen()
        previous = screen._extraction_read()
        screen.ocr = Mock(return_value=headers())
        screen.offset = 0

        def extent(_frame):
            return 10 + screen.offset, 210 + screen.offset, 1000

        def scroll(x, y, count, after_scroll=None):
            screen.scrolls.append(count)
            screen.offset -= count * 10
            return after_scroll()

        screen._extraction_scroll = scroll
        with (
            patch("src.tasks.extraction_shop.scrollbar_extent", side_effect=extent),
            patch("src.tasks.extraction_shop.grid_scroll_pixels", side_effect=[None, None, 300]),
        ):
            self.assertTrue(screen._scroll_extraction_page(-12, previous_boxes=previous))
        self.assertEqual([-12, 3, 3, 3], screen.scrolls)

    def test_scroll_backtracks_when_picture_moves_further_than_thumb_indicates(self):
        screen = TradeScreen()
        previous = screen._extraction_read()
        screen.ocr = Mock(return_value=headers())
        screen.offset = 0

        def extent(_frame):
            return 10 + screen.offset, 210 + screen.offset, 1000

        def scroll(x, y, count, after_scroll=None):
            screen.scrolls.append(count)
            screen.offset -= count * 5
            return after_scroll()

        screen._extraction_scroll = scroll
        with (
            patch("src.tasks.extraction_shop.scrollbar_extent", side_effect=extent),
            patch("src.tasks.extraction_shop.grid_scroll_pixels", side_effect=[500, 300]),
        ):
            self.assertTrue(screen._scroll_extraction_page(-12, previous_boxes=previous))
        self.assertEqual([-12, 3], screen.scrolls)

    def test_image_overlap_uses_actual_shop_grid(self):
        path = Path(__file__).resolve().parent / "fixtures/extraction_shop/terminal-grid.jpg"
        grid = cv2.imread(str(path))
        height, width = 1600, 2560
        top, bottom = round(height * 0.13), round(height * 0.885)
        left, right = round(width * 0.075), round(width * 0.685)
        grid = cv2.resize(grid, (right - left, bottom - top))
        previous = np.zeros((height, width, 3), dtype=np.uint8)
        previous[top:bottom, left:right] = grid
        current = previous.copy()
        shift = 250
        current[top : bottom - shift, left:right] = previous[top + shift : bottom, left:right]
        current[bottom - shift : bottom, left:right] = 0
        self.assertAlmostEqual(shift, grid_scroll_pixels(previous, current), delta=3)
        current[top:bottom, left:right] = 0
        self.assertIsNone(grid_scroll_pixels(previous, current))

    def test_scroll_stuck_is_bounded_and_never_buys(self):
        screen = TradeScreen()
        screen._extraction_scroll = Mock(side_effect=lambda *a, after_scroll=None: after_scroll())
        self.assertIsNone(screen._scroll_extraction_page(-3))
        self.assertEqual(3, screen._extraction_scroll.call_count)
        self.assertEqual([], screen.clicks)

    def test_return_to_top_uses_small_batches(self):
        screen = TradeScreen()
        screen.page = 2
        screen.sold = True
        screen._set_scrollbar()
        original = screen._extraction_scroll

        def scroll(x, y, count, after_scroll=None):
            if count > 0:
                screen.scrolls.append(count)
                screen.page = max(0, screen.page - 1)
                screen._set_scrollbar()
                return after_scroll()
            return original(x, y, count, after_scroll=after_scroll)

        screen._extraction_scroll = scroll
        self.assertEqual(0, screen._scan_extraction_shop())
        self.assertEqual([6, 6], [n for n in screen.scrolls if n > 0])

    def test_wrong_tab_does_not_scan_or_buy(self):
        screen = TradeScreen()
        screen.frame[:] = 0
        self.assertFalse(purchase_tab_active(screen.frame))
        self.assertIsNone(screen._scan_extraction_shop())
        self.assertEqual([], screen.clicks)

    def test_starting_at_bottom_requires_verified_scroll_to_top(self):
        screen = TradeScreen()
        screen.page = 2
        screen._set_scrollbar()
        screen._extraction_scroll = Mock(return_value=None)
        self.assertIsNone(screen._scan_extraction_shop())
        self.assertEqual([], screen.clicks)

    def test_already_bought_does_not_buy_again(self):
        screen = TradeScreen()
        screen.sold = True
        with patch("src.tasks.extraction_shop.scrollbar_at_bottom", side_effect=lambda _: screen.page == 2):
            self.assertEqual(0, screen._scan_extraction_shop())
        self.assertEqual([], screen.clicks)

    def test_missing_page_returns_home_and_records_uncertainty(self):
        screen = TradeScreen()
        screen._open_extraction_shop = Mock(return_value=False)
        self.assertEqual("待核查", screen.extraction_shop())
        screen.screenshot.assert_called_once()
        screen.ensure_main.assert_called_once_with(recheck_time=2, time_out=90)

    def test_lobby_animation_waits_for_cart_before_clicking(self):
        screen = TradeScreen()
        screen._extraction_read = Mock(return_value=[])
        screen.box_of_screen = Mock()
        screen.ocr = Mock(return_value=[box("危区探遗", 0.05, 0.20)])
        screen.click = Mock()
        screen._extraction_is_trade = Mock(return_value=True)

        def poll(condition, **kwargs):
            for _ in range(20):
                screen.next_frame()
                result = condition()
                if result:
                    return result
            return None

        screen.wait_until = Mock(side_effect=poll)
        with patch("src.tasks.extraction_shop.cart_position", side_effect=[None] * 8 + [(135, 912)]):
            self.assertTrue(screen._open_extraction_shop())
        screen.click.assert_called_once_with(135, 912, after_sleep=0.5)
        self.assertGreaterEqual(screen.frames, 9)
        screen.wait_until.assert_any_call(screen._extraction_is_trade, time_out=8, settle_time=0.3)

    def test_cart_timeout_never_clicks(self):
        screen = TradeScreen()
        screen._extraction_read = Mock(return_value=[])
        screen.box_of_screen = Mock()
        screen.ocr = Mock(return_value=[box("危区探遗", 0.05, 0.20)])
        screen.click = Mock()
        with patch("src.tasks.extraction_shop.cart_position", return_value=None):
            self.assertFalse(screen._open_extraction_shop())
        screen.click.assert_not_called()

    def test_scrollbar_needs_visible_thumb_at_bottom(self):
        image = np.zeros((HEIGHT, WIDTH, 3), dtype=np.uint8)
        x1, x2 = round(WIDTH * 0.734), round(WIDTH * 0.737)
        image[round(HEIGHT * 0.13) : round(HEIGHT * 0.25), x1:x2] = 90
        self.assertFalse(scrollbar_at_bottom(image))
        image[:] = 0
        image[round(HEIGHT * 0.78) : round(HEIGHT * 0.883), x1:x2] = 90
        self.assertTrue(scrollbar_at_bottom(image))
        image[:] = 0
        self.assertFalse(scrollbar_at_bottom(image))

    def test_new_sort_control_moves_scrollbar_bottom_above_old_boundary(self):
        image = np.zeros((1600, 2560, 3), dtype=np.uint8)
        image[1059:1349, 1883:1888] = 90
        self.assertFalse(scrollbar_at_bottom(image))

        image[1366:1418, 185:496] = 50
        image[1366:1369, 185:496] = 90
        self.assertFalse(scrollbar_at_bottom(image))
        image[1415:1418, 185:496] = 90
        self.assertTrue(scrollbar_at_bottom(image))

        image[1059:1349, 1883:1888] = 0
        image[1029:1319, 1883:1888] = 90
        self.assertFalse(scrollbar_at_bottom(image))

    def test_cart_template_matches_different_resolutions(self):
        template = cv2.imread(str(Path(__file__).resolve().parents[1] / "assets/extraction_shop_cart.png"), 0)
        for width, height in ((1280, 720), (1920, 1080), (2560, 1600)):
            with self.subTest(resolution=(width, height)):
                image = np.zeros((height, width, 3), dtype=np.uint8)
                scaled = cv2.resize(template, None, fx=width / WIDTH, fy=width / WIDTH)
                x, y = int(width * 0.04), int(height * 0.54)
                image[y : y + scaled.shape[0], x : x + scaled.shape[1]][scaled > 128] = (0, 240, 240)
                found = cart_position(image)
                self.assertIsNotNone(found)
                self.assertLess(abs(found[0] - x - scaled.shape[1] / 2), 5)
        self.assertIsNone(cart_position(np.zeros((HEIGHT, WIDTH, 3), dtype=np.uint8)))

    def test_cart_template_is_decoded_once_from_a_unicode_path(self):
        from src.tasks.extraction_shop import CART_TEMPLATE_PATH, _load_cart_template

        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "购物车.png"
            path.write_bytes(CART_TEMPLATE_PATH.read_bytes())
            with patch.object(cv2, "imdecode", wraps=cv2.imdecode) as decode:
                template = _load_cart_template(path)
                self.assertIsNotNone(template)
                self.assertIs(template, _load_cart_template(path))
                self.assertEqual(decode.call_count, 1)

    def test_cart_near_left_edge_in_observed_16_10_lobby(self):
        path = Path(__file__).resolve().parent / "fixtures/extraction_shop/lobby-left-panel-2560x1600.png"
        panel = cv2.imread(str(path))
        image = np.zeros((1600, 2560, 3), dtype=np.uint8)
        image[int(1600 * 0.30) : int(1600 * 0.78), : int(2560 * 0.13)] = panel
        for width, height in ((1280, 800), (1920, 1200), (2560, 1600)):
            with self.subTest(resolution=(width, height)):
                found = cart_position(cv2.resize(image, (width, height)))
                self.assertIsNotNone(found)
                self.assertAlmostEqual(53 * width / 2560, found[0], delta=4)
                self.assertAlmostEqual(912 * height / 1600, found[1], delta=4)
        # 保留大厅里的其他黄色图案，只移除购物车，不能误点其它入口。
        image[880:945, :95] = 0
        self.assertIsNone(cart_position(image))

    def test_observed_game_text_and_scrollbar_samples(self):
        root = Path(__file__).resolve().parent / "fixtures/extraction_shop"
        for name, at_bottom in (("shop-top", False), ("shop-detail", False), ("shop-bottom", True)):
            with self.subTest(sample=name):
                data = json.loads((root / (name + ".json")).read_text(encoding="utf-8"))
                boxes = [SimpleNamespace(**entry) for entry in data["boxes"]]
                self.assertTrue(trade_page(boxes, WIDTH, HEIGHT))
                self.assertEqual([], free_candidates(boxes, WIDTH, HEIGHT))
                self.assertIsNone(detail_state(boxes, WIDTH, HEIGHT))
                strip = cv2.imread(str(root / (name + "-scrollbar.png")))
                image = np.zeros((HEIGHT, WIDTH, 3), dtype=np.uint8)
                image[round(HEIGHT * 0.128) : round(HEIGHT * 0.885), round(WIDTH * 0.734) : round(WIDTH * 0.737)] = (
                    strip
                )
                self.assertEqual(at_bottom, scrollbar_at_bottom(image))
                self.assertEqual(not at_bottom, scrollbar_at_top(image))

    def test_detail_bounds_from_observed_paid_item(self):
        """只替换样本中的价格字段，验证其余实际 OCR 框可读；不是零价实购证据。"""
        path = Path(__file__).resolve().parent / "fixtures/extraction_shop/shop-detail.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        boxes = [SimpleNamespace(**entry) for entry in data["boxes"]]
        for entry in boxes:
            if entry.x > WIDTH * 0.75 and entry.name == "280":
                entry.name = "0"
            if entry.x > WIDTH * 0.74 and entry.name == "3816/280":
                entry.name = "3816/0"
        state = detail_state(boxes, WIDTH, HEIGHT)
        self.assertIsNotNone(state)
        self.assertEqual((5, 1, True), (state["stock"], state["quantity"], state["total_zero"]))
        label = state["quantity_box"]
        self.assertAlmostEqual(909, label.y + label.height / 2 + WIDTH * 0.0205, delta=3)

    def test_daily_switch_and_separate_task_registration(self):
        from src.config import config
        from src.tasks.DailyTask import DailyTask

        task = DailyTask.__new__(DailyTask)
        task.default_config = {}
        task.config_description = {}
        task._init_default_config()
        self.assertIs(task.default_config["危区探遗免费商品"], False)
        self.assertIn("危区探遗免费商品", [item[0] for item in task.build_task_plan()])
        old_order = ["DailyTask", "WeeklyTask", "ClearMapTask", "TestStartGame", "TestTask", "DiagnosisTask"]
        registered = [cls for _, cls in config["onetime_tasks"]]
        self.assertEqual(old_order, registered[: len(old_order)])
        self.assertEqual(1, registered.count("ExtractionShopTask"))
        self.assertNotIn("ExtractionShopTask", [cls for _, cls in config["trigger_tasks"]])

    def test_daily_runs_shop_only_after_opt_in(self):
        from src.tasks.DailyTaskRunner import DailyTaskRunner

        key = "危区探遗免费商品"
        for settings, expected_calls in (({}, 0), ({key: False}, 0), ({key: True}, 1)):
            with self.subTest(settings=settings):
                task = Mock()
                task.config = settings
                shop = Mock(return_value=True)
                runner = DailyTaskRunner(task, [(key, shop)])
                runner.execute_task(key, shop)
                self.assertEqual(expected_calls, shop.call_count)


if __name__ == "__main__":
    unittest.main()
