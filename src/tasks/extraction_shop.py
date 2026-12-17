"""危区探遗贸易站：只接受明确的零价证据，缺少证据时停止购买。"""

import re
from functools import lru_cache
from itertools import pairwise
from pathlib import Path

import cv2
import numpy as np

CART_TEMPLATE_PATH = Path(__file__).resolve().parents[2] / "assets/extraction_shop_cart.png"


def compact(text):
    return re.sub(r"\s+", "", text or "")


def in_region(boxes, width, height, bounds):
    left, top, right, bottom = bounds
    return [
        box
        for box in boxes
        if left * width <= box.x
        and box.x + box.width <= right * width
        and top * height <= box.y
        and box.y + box.height <= bottom * height
    ]


def named(boxes, text):
    return [box for box in boxes if compact(box.name) == text]


def trade_page(boxes, width, height):
    title = in_region(boxes, width, height, (0, 0, 0.3, 0.09))
    tabs = in_region(boxes, width, height, (0.60, 0, 1, 0.09))
    return (
        any("贸易站" in compact(box.name) for box in title)
        and all(named(tabs, tab) for tab in ("购买", "出售"))
        and bool(named(tabs, "交换") or named(tabs, "交換"))
    )


def purchase_tab_active(frame):
    height, width = frame.shape[:2]
    tab = frame[round(height * 0.023) : round(height * 0.065), round(width * 0.635) : round(width * 0.74)]
    hsv = cv2.cvtColor(tab, cv2.COLOR_BGR2HSV)
    orange = cv2.inRange(hsv, (0, 140, 140), (20, 255, 255))
    return np.mean(orange > 0) > 0.5


def purchase_button_state(frame):
    """返回购买按钮可用、禁用或无法辨认；不以文字存在当作可点击。"""
    height, width = frame.shape[:2]
    button = frame[round(height * 0.93) : round(height * 0.97), round(width * 0.84) : round(width * 0.97)]
    if not button.size:
        return None
    hsv = cv2.cvtColor(button, cv2.COLOR_BGR2HSV)
    orange = cv2.inRange(hsv, (0, 140, 140), (20, 255, 255))
    if np.mean(orange > 0) > 0.4:
        return True
    gray = cv2.inRange(hsv, (0, 0, 45), (179, 45, 210))
    if np.mean(gray > 0) > 0.55:
        return False
    return None


def _grid_column(box, width):
    """商品区有四列；只接受每张卡片中间的数字或状态文字。"""
    center = (box.x + box.width / 2) / width
    column = int((center - 0.072) // 0.156)
    if not 0 <= column < 4:
        return None
    within_card = (center - (0.072 + column * 0.156)) / 0.148
    return column if 0.25 <= within_card <= 0.78 else None


def _price_bar_at(box, frame):
    """价格栏两端是均匀深灰色，商品图片中间的数字不能当价格。"""
    height, width = frame.shape[:2]
    column = _grid_column(box, width)
    if column is None:
        return False
    left = round((0.072 + 0.156 * column) * width)
    card_width = round(0.148 * width)
    y = round(box.y + box.height / 2)
    if not 2 <= y < height - 2:
        return False
    gray = cv2.cvtColor(frame[y - 2 : y + 3, left : left + card_width], cv2.COLOR_BGR2GRAY)
    first = gray[:, round(card_width * 0.10) : round(card_width * 0.22)]
    last = gray[:, round(card_width * 0.78) : round(card_width * 0.90)]
    if first.size == 0 or last.size == 0:
        return False
    first_level, last_level = float(np.median(first)), float(np.median(last))
    return 20 <= first_level <= 105 and 20 <= last_level <= 105 and abs(first_level - last_level) <= 18


def _price_contradicted(candidate, grid, width, height):
    """同一价格栏若已识别为有价、补货中或未解锁，忽略免费候选。"""
    column = _grid_column(candidate, width)
    center_y = candidate.y + candidate.height / 2
    for other in grid:
        if other is candidate or other.confidence < 0.85 or _grid_column(other, width) != column:
            continue
        if abs(other.y + other.height / 2 - center_y) > height * 0.015:
            continue
        text = compact(other.name)
        if text in {"补货中", "補貨中", "未解锁", "未解鎖"}:
            return True
        if other.confidence >= 0.9 and re.fullmatch(r"[1-9][0-9]+", text):
            return True
    return False


def free_candidates(boxes, width, height, confidence=0.9, frame=None):
    """只从商品价格栏的完整「免费」或 0 找候选，详情另行核对。"""
    grid = in_region(boxes, width, height, (0.07, 0.13, 0.69, 0.885))
    return sorted(
        [
            box
            for box in grid
            if compact(box.name) in {"免费", "免費", "0"}
            and box.confidence >= confidence
            and (frame is None or _price_bar_at(box, frame))
            and not _price_contradicted(box, grid, width, height)
        ],
        key=lambda box: (box.y, box.x),
    )


def exhausted_tail(boxes, width, height):
    """完整四列补货中，紧接完整四列未解锁，确认到达免费商品末尾。"""
    grid = in_region(boxes, width, height, (0.07, 0.13, 0.69, 0.885))
    statuses = {"补货中": "补货中", "補貨中": "补货中", "未解锁": "未解锁", "未解鎖": "未解锁"}
    entries = []
    for box in grid:
        status = statuses.get(compact(box.name))
        column = _grid_column(box, width)
        if status and column is not None and box.confidence >= 0.85:
            entries.append((box.y + box.height / 2, column, status))
    rows = []
    for y, column, status in sorted(entries):
        if not rows or abs(y - rows[-1]["y"]) > height * 0.012:
            rows.append({"y": y, "cells": {}})
        row = rows[-1]
        row["cells"].setdefault(column, set()).add(status)
    for first, second in pairwise(rows):
        gap = second["y"] - first["y"]
        if not 0.105 * width <= gap <= 0.16 * width:
            continue
        if len(first["cells"]) != 4 or len(second["cells"]) != 4:
            continue
        if all(first["cells"].get(col) == {"补货中"} for col in range(4)) and all(
            second["cells"].get(col) == {"未解锁"} for col in range(4)
        ):
            return True
    return False


def detail_state(boxes, width, height):
    """分开核对单价、库存、数量与最终总价，任一项缺失都不可购买。"""
    if not trade_page(boxes, width, height):
        return None
    prices = in_region(boxes, width, height, (0.75, 0.13, 0.84, 0.22))
    if not any(compact(box.name) == "0" and box.confidence >= 0.9 for box in prices):
        return None
    stocks = in_region(boxes, width, height, (0.90, 0.18, 0.99, 0.30))
    stock_values = [
        int(m[1]) for box in stocks if box.confidence >= 0.9 and (m := re.fullmatch(r"库存([0-9]+)", compact(box.name)))
    ]
    if len(stock_values) != 1:
        return None
    bottom = in_region(boxes, width, height, (0.74, 0.72, 0.99, 1))
    quantity = [
        (box, int(m[1]))
        for box in bottom
        if box.confidence >= 0.9 and (m := re.fullmatch(r"数量([0-9]+)", compact(box.name)))
    ]
    # 高分辨率下“数量”和数字可能分成两个框；只接受同一行紧邻标签的数字。
    for label in named(bottom, "数量"):
        if label.confidence < 0.9:
            continue
        for value in bottom:
            if (
                value.confidence >= 0.9
                and re.fullmatch(r"[0-9]+", compact(value.name))
                and label.x + label.width <= value.x + value.width / 2
                and value.x <= label.x + label.width + width * 0.04
                and label.y <= value.y + value.height / 2 <= label.y + label.height
            ):
                quantity.append((label, int(compact(value.name))))
    totals = in_region(boxes, width, height, (0.74, 0.92, 0.817, 0.99))
    total_values = [
        compact(box.name)
        for box in totals
        if box.confidence >= 0.9 and re.fullmatch(r"[0-9]+/[0-9]+", compact(box.name))
    ]
    total_zero = len(total_values) == 1 and total_values[0].endswith("/0")
    buy = named(in_region(bottom, width, height, (0.82, 0.92, 0.99, 0.99)), "购买")
    restocking = bool(named(bottom, "补货中"))
    return {
        "stock": stock_values[0],
        "quantity": quantity[0][1] if len(quantity) == 1 else None,
        "quantity_box": quantity[0][0] if len(quantity) == 1 else None,
        "buy": buy[0] if len(buy) == 1 else None,
        "total_zero": total_zero,
        "sold": stock_values[0] == 0 and restocking,
    }


def free_confirmation(boxes, width, height):
    line = in_region(boxes, width, height, (0.28, 0.44, 0.72, 0.53))
    text = "".join(compact(box.name) for box in sorted(line, key=lambda box: box.x))
    return text == "是否确认花费0空白密钥进行购买" and all(box.confidence >= 0.9 for box in line)


def grid_signature(boxes, width, height):
    grid = in_region(boxes, width, height, (0.07, 0.13, 0.69, 0.885))
    return tuple(sorted((compact(box.name), round(box.y / height, 2), round(box.x / width, 2)) for box in grid))


def grid_scroll_pixels(previous, current):
    """匹配滚动前后的商品图像，确认实际位移；不能匹配时返回 None。"""
    if previous.shape != current.shape:
        return None
    height, width = previous.shape[:2]
    top, bottom = round(height * 0.13), round(height * 0.885)
    left, right = round(width * 0.075), round(width * 0.685)
    old_grid = cv2.cvtColor(previous[top:bottom, left:right], cv2.COLOR_BGR2GRAY)
    new_grid = cv2.cvtColor(current[top:bottom, left:right], cv2.COLOR_BGR2GRAY)
    if not old_grid.size or not new_grid.size:
        return None
    scale = min(1.0, 640 / old_grid.shape[1])
    if scale < 1:
        size = (round(old_grid.shape[1] * scale), round(old_grid.shape[0] * scale))
        old_grid = cv2.resize(old_grid, size, interpolation=cv2.INTER_AREA)
        new_grid = cv2.resize(new_grid, size, interpolation=cv2.INTER_AREA)
    patch_top = round(new_grid.shape[0] * 0.08)
    patch_bottom = round(new_grid.shape[0] * 0.38)
    template = new_grid[patch_top:patch_bottom, :]
    if template.size == 0 or float(np.std(template)) < 10:
        return None
    _, score, _, location = cv2.minMaxLoc(cv2.matchTemplate(old_grid, template, cv2.TM_CCOEFF_NORMED))
    if score < 0.85:
        return None
    return round((location[1] - patch_top) / scale)


def yellow_mask(frame):
    return cv2.inRange(cv2.cvtColor(frame, cv2.COLOR_BGR2HSV), (20, 100, 130), (40, 255, 255))


@lru_cache(maxsize=1)
def _load_cart_template(path):
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if data:
        return cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
    return None


def cart_position(frame):
    """用用户演示的黄色购物车作模板，避免把支援、兑换或开始探索当成商店。"""
    height, width = frame.shape[:2]
    template = _load_cart_template(CART_TEMPLATE_PATH)
    if template is None:
        return None
    # 16:10 大厅的购物车紧贴左边缘，按屏宽裁边会截断图标。
    x0, y0 = 0, int(height * 0.30)
    area = yellow_mask(frame)[y0 : int(height * 0.78), x0 : int(width * 0.13)]
    best = (0, None)
    for factor in np.linspace(0.55, 1.55, 31):
        scale = width / 1707 * factor
        tw, th = round(template.shape[1] * scale), round(template.shape[0] * scale)
        if tw < 8 or th < 8 or tw >= area.shape[1] or th >= area.shape[0]:
            continue
        resized = cv2.resize(template, (tw, th))
        _, score, _, location = cv2.minMaxLoc(cv2.matchTemplate(area, resized, cv2.TM_CCOEFF_NORMED))
        if score > best[0]:
            best = (score, (x0 + location[0] + tw // 2, y0 + location[1] + th // 2))
    return best[1] if best[0] >= 0.84 else None


def scrollbar_extent(frame):
    """取商品区细滚动条的滑块范围，忽略短线和空白。"""
    height, width = frame.shape[:2]
    top, bottom = round(height * 0.128), round(height * 0.885)
    strip = frame[top:bottom, round(width * 0.734) : round(width * 0.737)]
    gray = cv2.cvtColor(strip, cv2.COLOR_BGR2GRAY)
    bright = (np.max(gray, axis=1) >= 65).astype(np.uint8)
    runs = np.diff(np.r_[0, bright, 0].astype(np.int16))
    starts, ends = np.where(runs == 1)[0], np.where(runs == -1)[0]
    segments = [(start, end) for start, end in zip(starts, ends, strict=True) if end - start >= height * 0.02]
    if not segments:
        return None
    start, end = max(segments, key=lambda segment: segment[1] - segment[0])
    return start, end, bottom - top


def scrollbar_at_top(frame):
    extent = scrollbar_extent(frame)
    return bool(extent and extent[0] <= frame.shape[0] * 0.012)


def scrollbar_at_bottom(frame):
    """用旧版列表底边或新版排序控件上方的底边确认到底。"""
    extent = scrollbar_extent(frame)
    if extent is None:
        return False
    height, width = frame.shape[:2]
    if extent[1] >= extent[2] - height * 0.012:
        return True
    thumb_end = round(height * 0.128) + extent[1]
    if abs(thumb_end - height * 0.844) > height * 0.004:
        return False

    # 新版列表底部留给排序控件。用下拉框的上下边框确认布局，不依赖当前排序文字。
    left, right = round(width * 0.085), round(width * 0.175)
    top_edge = frame[round(height * 0.853) : round(height * 0.857), left:right]
    bottom_edge = frame[round(height * 0.883) : round(height * 0.887), left:right]
    top_inside = frame[round(height * 0.858) : round(height * 0.862), left:right]
    bottom_inside = frame[round(height * 0.878) : round(height * 0.882), left:right]
    return all(
        np.median(edge.max(axis=0)) - np.median(inside) >= 18
        for edge, inside in ((top_edge, top_inside), (bottom_edge, bottom_inside))
    )


class ExtractionShopMixin:
    def extraction_shop(self):
        return self._extraction_foreground(self._run_extraction_shop)

    def _extraction_foreground(self, operation):
        from src.interaction.foreground_scroll import run_in_foreground

        return run_in_foreground(self.hwnd.hwnd, operation)

    def _run_extraction_shop(self):
        self.info_set("current_task", "extraction_shop")
        self.info_set("危区探遗免费商品", "检查中")
        self.info_set("危区探遗已购买种类", 0)
        try:
            if not self._open_extraction_shop():
                return self._extraction_uncertain("未确认危区探遗贸易站")
            count = self._scan_extraction_shop()
            if count is None:
                reason = (
                    "部分免费商品的购买按钮不可用，请检查游戏内状态"
                    if getattr(self, "_extraction_blocked", False)
                    else "商品扫描或零价购买未确认完成"
                )
                return self._extraction_uncertain(reason)
            self.info_set("危区探遗免费商品", f"本次购买 {count} 种" if count else "当前无可购买的免费商品")
            self.log_info(f"危区探遗贸易站检查完成，本次购买 {count} 种免费商品")
            return True
        finally:
            self.ensure_main(recheck_time=2, time_out=90)

    def _extraction_uncertain(self, reason):
        self.info_set("危区探遗免费商品", f"待核查：{reason}")
        self.log_warning(reason)
        self.screenshot("extraction_shop_unconfirmed")
        return "待核查"

    def _extraction_read(self):
        self.next_frame()
        # 列表中的货币图标会拉低单个 0 的置信度；列表文字只用于发现候选。
        # 详情单价、库存、数量与总价仍由 detail_state 独立严格核对。
        return self.ocr(threshold=0.5)

    def _extraction_is_trade(self):
        return trade_page(self._extraction_read(), self.width, self.height) and purchase_tab_active(self.frame)

    def _open_extraction_shop(self):
        boxes = self._extraction_read()
        if trade_page(boxes, self.width, self.height):
            if purchase_tab_active(self.frame):
                return True
            buy_tab = named(in_region(boxes, self.width, self.height, (0.60, 0, 0.75, 0.09)), "购买")
            if len(buy_tab) != 1:
                return False
            self.click(buy_tab[0], after_sleep=0.4)
            return bool(self.wait_until(self._extraction_is_trade, time_out=3, settle_time=0.3))
        # 已停在危区探遗大厅时直接找购物车，方便单独运行。
        if not self.ocr(match=re.compile(r"危区探遗"), box=self.box_of_screen(0, 0.1, 0.28, 0.30)):
            self.ensure_main(recheck_time=2, time_out=90)
            if not self.wait_click_ocr(
                match=["限时开启"], box=self.box.top_right, time_out=4, after_sleep=0.5, raise_if_not_found=False
            ):
                return False
            if not self.wait_click_ocr(
                match=["危区探遗"], box=self.box.top_right, time_out=6, after_sleep=1, raise_if_not_found=False
            ):
                return False
        for _ in range(3):
            # 大厅有淡入与侧栏滑入动画，等待图标连续可见后才点击。
            position = self.wait_until(lambda: cart_position(self.frame), time_out=12, settle_time=0.5)
            if position is None:
                self.log_info("危区探遗大厅购物车等待超时")
                return False
            self.log_info(f"识别到危区探遗购物车 {position}")
            self.click(*position, after_sleep=0.5)
            if self.wait_until(self._extraction_is_trade, time_out=8, settle_time=0.3):
                return True
        return False

    def _extraction_detail(self):
        boxes = self._extraction_read()
        return self._extraction_detail_from_boxes(boxes)

    def _extraction_detail_from_boxes(self, boxes):
        if not trade_page(boxes, self.width, self.height) or not purchase_tab_active(self.frame):
            return None
        center = in_region(boxes, self.width, self.height, (0.25, 0.26, 0.75, 0.75))
        if named(center, "取消") or named(center, "确认"):
            return None
        # 固定同一帧，分区读取数字，避免货币图标和商品网格干扰详情识别。
        frame = self.frame
        focused = in_region(boxes, self.width, self.height, (0, 0, 1, 0.09))
        for bounds in ((0.75, 0.13, 0.84, 0.22), (0.90, 0.18, 0.99, 0.30), (0.74, 0.72, 0.99, 1)):
            focused.extend(self.ocr(box=self.box_of_screen(*bounds), frame=frame, threshold=0.9))
        return detail_state(focused, self.width, self.height)

    def _buy_extraction_free_item(self, candidate):
        self.click(candidate, after_sleep=0.4)
        state = self.wait_until(self._extraction_detail, time_out=3, settle_time=0.2)
        if not state or state["stock"] <= 0 or not state["total_zero"] or state["quantity_box"] is None:
            return False
        # “最大”按钮没有文字；其纵坐标取自当前数量标签，横坐标对应用户演示的 >|。
        label = state["quantity_box"]
        self.click(int(self.width * 0.956), int(label.y + label.height / 2 + self.width * 0.0205), after_sleep=0.3)
        state = self.wait_until(self._extraction_max_detail, time_out=3, settle_time=0.2)
        if not state:
            return False
        stock = state["stock"]
        for attempt in range(3):
            button = purchase_button_state(self.frame)
            if button is False:
                self.log_warning("免费商品购买按钮不可用，跳过该商品并检查其他商品")
                self.screenshot("extraction_shop_purchase_blocked")
                return "blocked"
            if button is not True:
                return False
            # 每次点击前都重新确认单价、总价、库存和最大数量。
            self.click(state["buy"], after_sleep=0.3)
            progress = self.wait_until(self._extraction_purchase_progress, time_out=5, settle_time=0.2)
            if progress:
                break
            # 最后再检查一次弹窗或售罄，避免延迟出现时重复点击。
            progress = self._extraction_purchase_progress()
            if progress:
                break
            state = self._extraction_max_detail()
            if not state or state["stock"] != stock:
                return False
            if purchase_button_state(self.frame) is False:
                self.log_warning("免费商品购买按钮不可用，跳过该商品并检查其他商品")
                self.screenshot("extraction_shop_purchase_blocked")
                return "blocked"
            if attempt < 2:
                self.log_warning("免费商品购买点击未见响应，重新核对后重试")
        else:
            return False
        status, boxes = progress
        if status == "confirm":
            buttons = in_region(boxes, self.width, self.height, (0.50, 0.64, 0.70, 0.73))
            confirm = named(buttons, "确认")
            if not free_confirmation(boxes, self.width, self.height) or len(confirm) != 1:
                cancel = named(in_region(boxes, self.width, self.height, (0.30, 0.64, 0.50, 0.73)), "取消")
                if cancel:
                    self.click(cancel[0], after_sleep=0.3)
                return False
            self.click(confirm[0], after_sleep=0.3)
            progress = self.wait_until(self._extraction_purchase_progress, time_out=5, settle_time=0.2)
            if not progress:
                return False
            status, _ = progress
        return status == "sold"

    def _extraction_max_detail(self):
        state = self._extraction_detail()
        if (
            state
            and state["stock"] > 0
            and state["quantity"] == state["stock"]
            and state["total_zero"]
            and state["buy"]
        ):
            return state
        return None

    def _extraction_purchase_progress(self):
        boxes = self._extraction_read()
        center = in_region(boxes, self.width, self.height, (0.25, 0.26, 0.75, 0.75))
        if named(center, "取消") and named(center, "确认"):
            return "confirm", boxes
        state = self._extraction_detail_from_boxes(boxes)
        return ("sold", boxes) if state and state["sold"] else None

    def _scan_extraction_shop(self):
        # 从顶端开始；复用已有的前台滚轮实现，每次移动后重新识别。
        self._extraction_blocked = False
        boxes = self._extraction_read()
        if not trade_page(boxes, self.width, self.height) or not purchase_tab_active(self.frame):
            return None
        for _ in range(20):
            if scrollbar_at_top(self.frame):
                break
            boxes = self._scroll_extraction_page(6, previous_boxes=boxes)
            if boxes is None:
                return None
        if not scrollbar_at_top(self.frame):
            return None
        count = 0
        for _ in range(40):
            blocked_positions = []
            for _ in range(40):
                if not trade_page(boxes, self.width, self.height) or not purchase_tab_active(self.frame):
                    return None
                candidates = [
                    candidate
                    for candidate in free_candidates(boxes, self.width, self.height, confidence=0.5, frame=self.frame)
                    if not any(
                        _grid_column(candidate, self.width) == column and abs(candidate.y - y) <= self.height * 0.015
                        for column, y in blocked_positions
                    )
                ]
                if not candidates:
                    break
                result = self._buy_extraction_free_item(candidates[0])
                if result == "blocked":
                    self._extraction_blocked = True
                    blocked_positions.append((_grid_column(candidates[0], self.width), candidates[0].y))
                    boxes = self._extraction_read()
                    continue
                if result is not True:
                    return None
                count += 1
                self.info_set("危区探遗已购买种类", count)
                boxes = self._extraction_read()
            else:
                return None
            if not grid_signature(boxes, self.width, self.height):
                return None
            if exhausted_tail(boxes, self.width, self.height):
                self.log_info("已扫描到连续的补货中及未解锁商品")
                return None if self._extraction_blocked else count
            if scrollbar_at_bottom(self.frame):
                return None if self._extraction_blocked else count
            boxes = self._scroll_extraction_page(-12, previous_boxes=boxes)
            if boxes is None:
                return None
        return None

    def _scroll_extraction_page(self, count, previous_boxes=None):
        previous = self._extraction_read() if previous_boxes is None else previous_boxes
        if not trade_page(previous, self.width, self.height) or not purchase_tab_active(self.frame):
            return None
        previous_frame = self.frame.copy()
        previous_extent = scrollbar_extent(self.frame)
        if previous_extent is None:
            self.log_info("未识别到贸易站滚动条，无法确认扫描范围重叠")
            return None

        def move(amount, reference):
            for _ in range(3):
                stable = None

                def changed():
                    nonlocal stable
                    extent = scrollbar_extent(self.frame)
                    if extent is None:
                        stable = None
                        return None
                    distance = extent[0] - reference[0]
                    moved = distance < -2 if amount > 0 else distance > 2
                    at_boundary = scrollbar_at_top(self.frame) if amount > 0 else scrollbar_at_bottom(self.frame)
                    same = (
                        stable is not None and max(abs(a - b) for a, b in zip(extent[:2], stable[:2], strict=True)) <= 1
                    )
                    stable = extent
                    return extent if same and (moved or at_boundary) else None

                result = self._extraction_scroll(
                    0.50,
                    0.60,
                    amount,
                    after_scroll=lambda: self.wait_until(changed, time_out=3, settle_time=0.15),
                )
                if result is not None:
                    return result
            return None

        extent = move(count, previous_extent)
        if extent is None:
            self.log_info("贸易站滚动后未确认列表变化，停止扫描")
            return None

        if count < 0:
            # 滑块位移和商品图片同时确认半屏重叠；过大或无法确认时先回退。
            max_move = (previous_extent[1] - previous_extent[0]) * 0.5
            for _ in range(16):
                distance = extent[0] - previous_extent[0]
                if distance <= 2:
                    self.log_info("贸易站滚动方向或重叠范围不确定")
                    return None
                if distance <= max_move:
                    pixels = grid_scroll_pixels(previous_frame, self.frame)
                    viewport_height = self.height * (0.885 - 0.13)
                    if pixels is not None and 2 < pixels <= viewport_height * 0.5:
                        break
                self.log_info("贸易站滚动重叠不足或无法确认，向上回退")
                before = extent
                extent = move(3, before)
                if extent is None or extent[0] >= before[0] - 2:
                    return None
            else:
                return None

        # 页面稳定只检查滚动条；最后对这一帧识别一次，不在轮询时反复 OCR。
        boxes = self.ocr(frame=self.frame, threshold=0.5)
        if not trade_page(boxes, self.width, self.height) or not purchase_tab_active(self.frame):
            return None
        return boxes

    def _extraction_scroll(self, x, y, count, after_scroll):
        self.scroll_relative(x, y, count)
        return after_scroll()
