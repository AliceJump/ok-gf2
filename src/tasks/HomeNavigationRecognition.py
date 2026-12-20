"""Match the PC client's navigation shortcut in its upper-left toolbar."""

from functools import lru_cache
from pathlib import Path
import re

import cv2
import numpy as np
from ok import Box
from src.tasks.FixedText import fixed_text_matches, normalize_text
from src.tasks.UiGeometry import reference_frame


def resource_download_page(boxes, width, height):
    """The PC patcher shows a version, downloaded/total bytes and a transfer rate."""
    if width <= 0 or height <= 0:
        return False
    version = progress = speed = False
    for box in boxes:
        x, y = (box.x + box.width / 2) / width, (box.y + box.height / 2) / height
        text = normalize_text(box.name).upper()
        if x <= .25 and y <= .12 and re.match(r'VER[:.]?\d+\.\d+\.', text):
            version = True
        elif .35 <= x <= .65 and .76 <= y <= .94 and re.search(
                r'\d+(?:\.\d+)?[KMG]?B/\d+(?:\.\d+)?[KMG]?B', text):
            progress = True
        elif .60 <= x <= .90 and .78 <= y <= .95 and re.search(r'\d+(?:\.\d+)?[KMG]?B/S', text):
            speed = True
    # A missing OCR line is common. A resource label or version alone
    # must never turn a regular game page into a download wait.
    return sum((version, progress, speed)) >= 2


def personal_information_page(boxes, width, height):
    """Recognize the profile by fixed labels and layout, never account values."""
    if width <= 0 or height <= 0:
        return False

    def texts(region):
        return [normalize_text(box.name) for box in boxes
                if region[0] <= (box.x + box.width / 2) / width <= region[2]
                and region[1] <= (box.y + box.height / 2) / height <= region[3]]

    header = texts((.60, 0, 1, .13))
    if not any(fixed_text_matches(text, '个人信息') for text in header):
        return False
    if not any(fixed_text_matches(text, '资源', '设置') for text in header):
        return False
    # All of these are fixed labels. UID digits, nicknames, levels and owned
    # characters are deliberately not part of the page identity.
    return (any('UID' in text.upper() for text in texts((.08, .20, .29, .47)))
            or any(fixed_text_matches(text, '人形展示') for text in texts((.54, .14, .90, .35)))
            or any(fixed_text_matches(text, '助战人形', '更换名片')
                   for text in texts((.15, .55, .55, .99))))


@lru_cache(maxsize=1)
def templates():
    folder = Path(__file__).resolve().parents[2] / 'assets/images/daily_status'
    return [cv2.imread(str(folder / f'return_navigation_{theme}.png'), cv2.IMREAD_GRAYSCALE)
            for theme in ('light', 'dark')]


def navigation_button(frame):
    if not isinstance(frame, np.ndarray) or frame.ndim != 3:
        return None
    height, width = frame.shape[:2]
    if height < 360 or width < 640:
        return None
    view = reference_frame(frame, (1918, 1053))
    if view is None:
        return None
    # This toolbar is anchored to the top left. Extra window width/height
    # does not move it or stretch the return glyph.
    left = round(1918 * .015)
    crop = cv2.cvtColor(view[:round(1053 * .12), left:round(1918 * .16)], cv2.COLOR_BGR2GRAY)
    scale_x, scale_y = width / view.shape[1], height / view.shape[0]
    best = None
    for original in templates():
        if original is None:
            continue
        for ratio in (.85, 1., 1.15):
            template = cv2.resize(original, None, fx=ratio, fy=ratio)
            th, tw = template.shape[:2]
            if crop.shape[0] < th or crop.shape[1] < tw:
                continue
            scores = cv2.matchTemplate(crop, template, cv2.TM_CCOEFF_NORMED)
            # Shape correlation is independent of hue, brightness and polarity:
            # the same glyph may be black on a light toolbar or white on dark.
            score, point = cv2.minMaxLoc(np.abs(scores))[1::2]
            if score < .90:
                continue
            x, y = point
            if best is None or score > best.confidence:
                best = Box(round((left + x) * scale_x), round(y * scale_y),
                           round(tw * scale_x), round(th * scale_y),
                           name='返回导航', confidence=score)
    return best


def dialog_sample(frame):
    if not isinstance(frame, np.ndarray) or frame.ndim != 3:
        return None
    h, w = frame.shape[:2]
    if min(h, w) < 32:
        return None
    crop = frame[round(h * .15):round(h * .88), round(w * .18):round(w * .88)]
    return cv2.resize(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), (96, 64))


def dialog_unchanged(previous, current):
    if previous is None or current is None:
        return None
    return float(cv2.absdiff(previous, current).mean()) <= 8
