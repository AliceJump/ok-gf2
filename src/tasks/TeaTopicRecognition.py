"""Read the tea conversation's side buttons without issuing input.

Only call this while waiting for the tea conversation. A green check on the
right means the topic was used; the orange speech icon denotes a hidden topic,
which can also have been used. Locate both inside the same pale capsule before
ranking. Text contrast remains a fallback when the icon cannot be established.
No character names or exact topic count are required.
"""

from dataclasses import dataclass
import re

import cv2
import numpy as np
from ok import Box


UNREAD_CONTRAST = 105.0
READ_CONTRAST = 75.0
MIN_BACKGROUND = 150.0
YELLOW_FRACTION = .025
_OTHER_CONTROLS = re.compile(
    r'^(?:跳过|自动|确认|确定|取消|返回|离开|饮用|品尝|享用|下一步|'
    r'开始制作|制作|退出|茶歇一刻|今日已完成|今日次数|点击.*继续)$')
_LOCKED = re.compile(r'未解锁|尚未解锁|解锁后|已锁定|条件未达成|条件未满足|等级不足')


@dataclass(frozen=True)
class TeaTopic:
    box: object
    text: str
    status: str
    rank: float
    contrast: float | None = None
    yellow_fraction: float = 0.0
    checked: bool = False
    hidden: bool = False
    button: tuple | None = None


def _symbol_present(crop, mask, height):
    """Find a compact centered icon with its light check/dots inside it."""
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), 8)
    for x, y, w, h, area in stats[1:count]:
        if not (.28 * height <= w <= .78 * height and .28 * height <= h <= .78 * height
                and .7 <= w / h <= 1.35 and .4 <= area / (w * h) <= .95
                and abs(x + w / 2 - crop.shape[1] / 2) <= height * .18
                and abs(y + h / 2 - crop.shape[0] / 2) <= height * .18):
            continue
        icon = crop[y:y + h, x:x + w]
        yy, xx = np.ogrid[:h, :w]
        center = ((xx - (w - 1) / 2) / (w * .36)) ** 2 + ((yy - (h - 1) / 2) / (h * .36)) ** 2 <= 1
        light = (icon.min(axis=2) >= 200) & (np.ptp(icon.astype(np.int16), axis=2) <= 35)
        if np.count_nonzero(light & center) >= max(3, w * h * .025):
            return True
    return False


def _capsules_at_threshold(bgr, pale, width, height):
    """Use full capsule geometry so OCR padding cannot sample the cafe scene."""
    contours, _ = cv2.findContours(pale, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    result = []
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        cx, cy = (x + w / 2) / width, (y + h / 2) / height
        if not (.20 <= cy <= .76 and (.045 <= cx <= .36 or .64 <= cx <= .965)
                and .14 <= w / width <= .34 and .025 <= h / height <= .095
                and 4 <= w / h <= 11 and cv2.contourArea(contour) / (w * h) >= .80
                and float(pale[y:y + h, x:x + w].mean()) >= .62):
            continue
        left = bgr[y:y + h, x:x + h]
        right = bgr[y:y + h, x + w - h:x + w]
        blue, green, red = cv2.split(left.astype(np.int16))
        orange = (red >= 145) & (red - green >= 25) & (green - blue >= 15)
        gray = ((np.ptp(left.astype(np.int16), axis=2) < 35)
                & (left.mean(axis=2) > 45) & (left.mean(axis=2) < 190))
        hidden = _symbol_present(left, orange, h)
        speech = hidden or _symbol_present(left, gray, h)
        blue, green, red = cv2.split(right.astype(np.int16))
        check = (green >= 100) & (green - red >= 18) & (green - blue >= 8)
        checked = _symbol_present(right, check, h)
        # A pale scene rectangle alone must not establish an unchecked topic.
        if speech or checked:
            result.append(((x, y, w, h), checked, hidden, speech))
    return result


def _capsules(frame, width, height):
    bgr = frame[:, :, :3]
    minimum = bgr.min(axis=2)
    neutral = np.ptp(bgr.astype(np.int16), axis=2) <= 40
    result = []
    # Pale wallpaper can connect to the outer border. Brighter masks separate
    # the inner capsule, including mildly dim frames; icons are still required.
    for threshold in (165, 215):
        pale = ((minimum >= threshold) & neutral).astype(np.uint8)
        for capsule in _capsules_at_threshold(bgr, pale, width, height):
            x, y, w, h = capsule[0]
            if any(abs(x + w / 2 - ox - ow / 2) < min(w, ow) * .3
                   and abs(y + h / 2 - oy - oh / 2) < min(h, oh) * .5
                   for (ox, oy, ow, oh), *_ in result):
                continue
            result.append(capsule)
    return result


def _button_for(box, capsules):
    for capsule in capsules:
        x, y, w, h = capsule[0]
        overlap_x = min(box.x + box.width, x + w) - max(box.x, x)
        overlap_y = min(box.y + box.height, y + h) - max(box.y, y)
        if overlap_x >= box.width * .75 and overlap_y >= box.height * .75:
            return capsule
    return None


def _positioned_topic(box, width, height):
    text = re.sub(r'\s+', '', box.name or '')
    if not 2 <= len(text) <= 24 or _OTHER_CONTROLS.fullmatch(text):
        return None
    if not re.search(r'[\u3400-\u9fffA-Za-z]', text):
        return None
    if not (0 <= box.x < box.x + box.width <= width
            and 0 <= box.y < box.y + box.height <= height):
        return None
    cx, cy = (box.x + box.width / 2) / width, (box.y + box.height / 2) / height
    # Exclude the character, speaker name, subtitle and top-right skip control.
    if not (.20 <= cy <= .76 and (.045 <= cx <= .36 or .64 <= cx <= .965)):
        return None
    if not (.018 <= box.width / width <= .26 and .011 <= box.height / height <= .055):
        return None
    return text


def _appearance(frame, box, button=None):
    """Return None if the OCR text has no pale button background evidence."""
    height, width = frame.shape[:2]
    x1, y1 = max(0, int(box.x)), max(0, int(box.y))
    x2, y2 = min(width, int(np.ceil(box.x + box.width))), min(height, int(np.ceil(box.y + box.height)))
    pad = max(2, round(box.height * .28))
    if button is not None:
        bx, by, bw, bh = button
        # OCR sometimes includes the speech icon or the capsule outline. Both
        # belong to the button but must not contaminate text-color evidence.
        x1, x2 = max(x1, bx + round(bh * .88)), min(x2, bx + bw - round(bh * .8))
        y1, y2 = max(y1, by + round(bh * .18)), min(y2, by + round(bh * .82))
        bands = frame[by + round(bh * .22):by + round(bh * .78),
                      bx + bh:bx + bw - bh, :3]
    else:
        if y1 - pad < 0 or y2 + pad > height:
            return None
        bands = np.concatenate((frame[y1 - pad:y1, x1:x2, :3],
                                frame[y2:y2 + pad, x1:x2, :3]), axis=0)
    if x2 <= x1 or y2 <= y1 or not bands.size:
        return None
    text = frame[y1:y2, x1:x2, :3]
    # Flat bands immediately above/below text distinguish capsule labels from
    # scene signs and subtitle glyphs. Avoid the speech icon at the left edge.
    gray_bands = cv2.cvtColor(bands, cv2.COLOR_BGR2GRAY)
    background = float(np.median(gray_bands))
    neutral = np.ptp(bands.astype(np.int16), axis=2) <= 35
    if (background < MIN_BACKGROUND or float(neutral.mean()) < .70
            or (button is None and float(np.percentile(gray_bands, 85) - np.percentile(gray_bands, 15)) > 32)):
        return None
    gray = cv2.cvtColor(text, cv2.COLOR_BGR2GRAY).astype(np.float32)
    # Pixels noticeably different from the pale background form the glyphs.
    # The core percentile avoids antialiasing falsely making dark text gray.
    blue, green, red = cv2.split(text.astype(np.int16))
    yellow = ((red >= 120) & (red - blue >= 40) & (green - blue >= 22)
              & (red >= green - 8) & (red - green <= 110))
    yellow_fraction = float(yellow.mean())
    # Bright yellow can have almost the same luminance as the capsule. Its
    # chromatic contrast is still glyph evidence; do not require dark pixels.
    ink = (gray < background - 18) | yellow
    if np.count_nonzero(ink) < max(6, text.shape[0] * text.shape[1] * .025):
        return None
    contrast = max(0., background - float(np.percentile(gray[ink], 25)))
    return contrast, yellow_fraction


def _has_explicit_lock(box, boxes, height):
    """Pair a small condition line directly under this label, not another row."""
    for other in boxes:
        if not _LOCKED.search(re.sub(r'\s+', '', other.name or '')):
            continue
        if other is box:
            return True
        dy = other.y - box.y
        overlap = min(box.x + box.width, other.x + other.width) - max(box.x, other.x)
        if (0 <= dy <= max(box.height * 2, height * .045)
                and overlap >= min(box.width, other.width) * .65):
            return True
    return False


def read_tea_topics(frame, boxes, width, height):
    """Return current side-button candidates, best unused/hidden topic first.

    ``box`` remains the original screen-coordinate OCR box. Missing/mismatched
    frames produce ``unknown`` rather than invented color evidence. A locked
    state requires explicit lock text; absence of a hidden topic is not a lock.
    The caller owns waiting for stable choices, bounded retries and verifying
    that a chosen topic actually advances the conversation.
    """
    if width <= 0 or height <= 0:
        return []
    has_image = (isinstance(frame, np.ndarray) and frame.dtype == np.uint8
                 and frame.ndim == 3 and frame.shape[2] in (3, 4)
                 and frame.shape[:2] == (height, width))
    boxes = list(boxes or [])
    capsules = _capsules(frame, width, height) if has_image else []
    found = []
    for box in boxes:
        text = _positioned_topic(box, width, height)
        if text is None:
            continue
        capsule = _button_for(box, capsules)
        button, checked, hidden, speech = capsule if capsule else (None, False, False, False)
        appearance = _appearance(frame, box, button) if has_image else None
        if has_image and appearance is None:
            continue
        contrast, yellow = appearance if appearance is not None else (None, 0.)
        if _has_explicit_lock(box, boxes, height):
            status, base = 'locked', -1000.
        elif checked:
            status, base = 'read', 0.
        elif yellow >= YELLOW_FRACTION:
            status, base = 'unread', 3000.
        elif contrast is not None and contrast >= UNREAD_CONTRAST:
            status, base = 'unread', 3000. if hidden else 2000.
        elif contrast is not None and contrast <= READ_CONTRAST:
            status, base = 'read', 0.
        else:
            status, base = 'unknown', 1000.
        candidate = TeaTopic(box, text, status, base + (contrast or 0.), contrast, yellow,
                             checked, hidden, button)
        # OCR can emit the same label twice; never treat that as extra choices.
        overlap = next((index for index, other in enumerate(found)
                        if (button is not None and button == other.button) or
                        (abs((box.x + box.width / 2) - (other.box.x + other.box.width / 2))
                        < min(box.width, other.box.width) * .5
                        and abs((box.y + box.height / 2) - (other.box.y + other.box.height / 2))
                        < min(box.height, other.box.height) * .7)), None)
        if overlap is None:
            found.append(candidate)
        elif float(getattr(box, 'confidence', 0) or 0) > float(getattr(found[overlap].box, 'confidence', 0) or 0):
            found[overlap] = candidate
    # A missing/misread hidden title must not make us choose an already-used
    # neighbor. Require its actual orange speech icon and complete capsule,
    # plus other recognized topics on this same tea screen; never guess a slot.
    if len({topic.button for topic in found if topic.button is not None}) >= 2:
        for button, checked, hidden, speech in capsules:
            if not hidden or any(topic.button == button for topic in found):
                continue
            x, y, w, h = button
            box = Box(x + h, y + round(h * .2), w - 2 * h, round(h * .6), name='隐藏话题（图形识别）')
            appearance = _appearance(frame, box, button)
            if appearance is None:
                continue
            contrast, yellow = appearance
            locked = _has_explicit_lock(box, boxes, height)
            if locked:
                status, rank = 'locked', -1000.
            elif checked:
                status, rank = 'read', 0.
            elif contrast >= UNREAD_CONTRAST or yellow >= YELLOW_FRACTION:
                status, rank = 'unread', 3000.
            elif contrast <= READ_CONTRAST:
                status, rank = 'read', 0.
            else:
                status, rank = 'unknown', 1000.
            found.append(TeaTopic(box, box.name, status, rank + contrast, contrast, yellow,
                                  checked=checked, hidden=True, button=button))
    return sorted(found, key=lambda topic: (-topic.rank, topic.box.y, topic.box.x))
