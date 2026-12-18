"""从同一帧的 OCR 和图标坐标查找关卡，只有明确的勾和锁才能跳过详情。"""

from dataclasses import dataclass
from enum import StrEnum

import cv2
import numpy as np

from src.tasks.map_recognition import match_one_to_one


class State(StrEnum):
    PASSED = "已通过"
    OPEN = "待查详情"
    LOCKED = "前置未过"
    UNKNOWN = "未确认"


@dataclass(frozen=True)
class Card:
    name: str
    state: State
    x: int
    y: int
    w: int
    h: int
    edge: str = ""
    reason: str = ""
    lock: tuple[int, int] | None = None
    lock_zone: tuple[int, int, int, int] | None = None

    @property
    def center(self):
        return self.x + self.w // 2, self.y + self.h // 2

    @property
    def label(self):
        return self.name or f"关卡{self.center}"


def merge_maps(boxes, icons, width, height):
    """同一位置只检查一次。优先保留完整编号和文字框，图标也能独立补漏。"""
    merged = list(boxes)
    dx, dy = 40 * width / 1920, 40 * height / 1080
    for icon in icons:
        cx, cy = icon.center()
        if not any(
            (abs(box.x - icon.x) < dx and abs(box.y - icon.y) < dy)
            or (abs(box.center()[1] - cy) < dy and box.x - width * 0.08 <= cx <= box.x + box.width + dx)
            for box in merged
        ):
            merged.append(icon.copy())
    return sorted(merged, key=lambda box: (box.x, box.y))


def _badge(patch):
    """在节点上沿找橙色圆底和白色折线，忽略星级等装饰。"""
    orange = cv2.inRange(patch, (1, 130, 140), (22, 255, 255))
    contours, _ = cv2.findContours(orange, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        if not (9 <= w <= 26 and 0.72 <= h / w <= 1.35):
            continue
        white = cv2.inRange(patch[y : y + h, x : x + w], (0, 0, 178), (179, 100, 255))
        tick = cv2.resize(white, (20, 20), interpolation=cv2.INTER_AREA)
        if all(part.mean() > 54 for part in (tick[8:13, 3:7], tick[11:16, 6:11], tick[5:11, 12:17])):
            return True
    return False


def _lock_shapes():
    """只描述挂锁的锁梁和锁身，允许标记出现在节点内不同位置。"""
    lock = np.zeros((18, 18), np.uint8)
    lock[8:17, 2:16] = 255
    lock[1:3, 5:13] = 255
    lock[2:7, 4:6] = lock[2:7, 12:14] = 255
    return tuple(cv2.resize(lock, (size, size)) for size in range(15, 22))


_LOCKS = _lock_shapes()


def _locked(neutral):
    for shape in _LOCKS:
        if min(neutral.shape) < len(shape):
            continue
        _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(neutral, shape, cv2.TM_CCOEFF_NORMED))
        if score > 0.76:
            # 水平装饰条也可能像锁身，必须同时看到锁梁。
            arm = neutral[y : y + len(shape) * 2 // 5, x : x + len(shape)]
            if np.mean(arm[shape[: len(arm)] > 128]) > 105:
                return True
    return False


def _lock_centers(hsv):
    """独立找锁身，再验证锁梁。即使 OCR 漏掉整行文字，仍有未过前置的证据。"""
    neutral = cv2.inRange(hsv, (0, 0, 139), (179, 63, 255))
    bodies = cv2.morphologyEx(neutral, cv2.MORPH_OPEN, np.ones((5, 9), np.uint8))
    for x, y, w, h, _ in cv2.connectedComponentsWithStats(bodies)[2][1:].tolist():
        if not (0.1 * len(hsv) < y < 0.9 * len(hsv) and 10 <= w <= 20 and 6 <= h <= 13):
            continue
        if _locked(neutral[y - 16 : y + h + 5, max(0, x - 6) : x + w + 6]):
            yield x + w // 2, y


def read_cards(frame, boxes, icons=()):
    """以编号或指引的位置为准，检查附近的标记，不需要先识别卡面。"""
    if frame is None or not frame.size:
        return []
    height, width = frame.shape[:2]
    merged = merge_maps(boxes, icons, width, height)
    scale = max(width / 1280, height / 800)
    size = round(width / scale), round(height / scale)
    image = cv2.resize(frame, size, interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    locks = list(_lock_centers(hsv))
    cards = []
    for box in merged:
        x, y = (round(v / scale) for v in box.center())
        left = round(box.x / scale)
        right = round((box.x + box.width) / scale)
        edge = "左" if left <= 4 else "右" if right >= size[0] - 4 else ""
        name = box.name if box in boxes else ""
        # 同行相邻编号按中点分界，避免借用邻关标记。
        row = [round(b.center()[0] / scale) for b in merged if abs(b.center()[1] / scale - y) < 35]
        lo = max([0, left - 120] + [(p + x) // 2 for p in row if p < x])
        hi = min([size[0], right + (40 if name else 128)] + [(p + x) // 2 for p in row if p > x])
        top = hsv[max(0, y - 48) : y + 3, max(lo, x - 12) : hi]
        zone = tuple(round(v * scale) for v in (lo, y - 22, hi, y + 22))
        lock = next((p for p in locks if lo <= p[0] < hi and abs(p[1] - y) <= 22), None)
        if lock:
            locks.remove(lock)
            lock = tuple(round(v * scale) for v in lock)
            state, reason = State.LOCKED, "挂锁"
        elif top.size and _badge(top):
            state, reason = State.PASSED, "首通勾"
        elif edge:
            state, reason = State.UNKNOWN, f"{edge}侧裁切"
        else:
            state, reason = State.OPEN, ""
        cards.append(Card(name, state, box.x, box.y, box.width, box.height, edge, reason, lock, zone))
    for x, y in locks:
        cx, cy = round(x * scale), round(y * scale)
        radius = round(9 * scale)
        cards.append(
            Card(
                "",
                State.LOCKED,
                cx - radius,
                cy - radius,
                radius * 2,
                radius * 2,
                reason="挂锁，未读到编号",
                lock=(cx, cy),
            )
        )
    return sorted(cards, key=lambda c: (c.x, c.y))


def same_view(previous, current, tolerance):
    """只比较位置和状态，编号抖动不影响地图稳定性。"""

    def matches(a, b):
        return (
            a.state == b.state
            and a.edge == b.edge
            and abs(a.center[0] - b.center[0]) <= tolerance
            and abs(a.center[1] - b.center[1]) <= tolerance
        )

    return bool(current) and match_one_to_one(previous, current, matches)
