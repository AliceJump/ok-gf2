"""Recognize the PC mailbox from its controls, without reading mail."""

import re
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from src.tasks.FixedText import normalize_text
from src.tasks.RewardTabs import has_tab_underline
from src.tasks.UiGeometry import anchored_roi, reference_frame

_EMPTY_FEEDBACK = re.compile(
    r'^(?:当前|目前)?(?:已无|暂无|没有|无)可领取(?:物品|附件)'
    r'(?:[。.!！…，,；;:：].{0,16})?$')
_EMPTY_OR_LIMIT = re.compile(r'无可领取物品,?或有道具库存达到上限[。.!！]?')
_REWARD_TITLE = re.compile(r'^[^\u3400-\u9fffA-Za-z]*(?:获得道具|获得奖励|Rewards?Obtained|ItemsObtained)'
                           r'[^\u3400-\u9fffA-Za-z]*$', re.I)


def mail_feedback_candidates(boxes, width, height):
    """Known centered toast/reward-title shapes, never explanatory mail prose."""
    result = []
    for box in boxes:
        text = normalize_text(box.name)
        x, y = (box.x + box.width / 2) / width, (box.y + box.height / 2) / height
        if (box.height / height > .08 or box.width / width > .6):
            continue
        if _REWARD_TITLE.fullmatch(text) and .35 <= x <= .65 and .05 <= y <= .28:
            result.append(('reward', box))
        elif _EMPTY_OR_LIMIT.fullmatch(text):
            # 2026-12-16: this combined toast gives no hint which condition
            # applies. Keep it separate from an unambiguous empty mailbox.
            if .46 <= x <= .54 and .42 <= y <= .55:
                result.append(('empty_or_limit', box))
        elif ('库存' not in text and _EMPTY_FEEDBACK.fullmatch(text)
              and .30 <= x <= .70 and .24 <= y <= .67):
            result.append(('empty', box))
    return result


def mail_frame_snapshot(frame):
    return (frame.copy() if isinstance(frame, np.ndarray) and frame.ndim == 3
            and frame.shape[2] >= 3 else None)


def new_mail_feedback(current, baseline, width, height, before=None, after=None):
    """Keep separate positions; OCR changes alone do not create a new popup."""
    found = set()
    for kind, box in current:
        same_position = False
        for old_kind, old in baseline:
            # Reading a longer or shorter suffix on the same toast is not
            # a new response to the current claim.
            if old_kind != kind and 'reward' in (old_kind, kind):
                continue
            overlap = (max(0, min(box.x + box.width, old.x + old.width) - max(box.x, old.x))
                       * max(0, min(box.y + box.height, old.y + old.height) - max(box.y, old.y)))
            area = min(box.width * box.height, old.width * old.height)
            close = (abs(box.x + box.width / 2 - old.x - old.width / 2) <= width * .025
                     and abs(box.y + box.height / 2 - old.y - old.height / 2) <= height * .018)
            if close or (area > 0 and overlap / area >= .6):
                same_position = True
                break
        if same_position:
            continue
        if (isinstance(before, np.ndarray) and isinstance(after, np.ndarray)
                and before.shape == after.shape and before.shape[:2] == (height, width)):
            x1, y1 = max(0, int(box.x) - 6), max(0, int(box.y) - 6)
            x2 = min(width, int(box.x + box.width) + 6)
            y2 = min(height, int(box.y + box.height) + 6)
            previous, latest = before[y1:y2, x1:x2, :3], after[y1:y2, x1:x2, :3]
            # An OCR miss of unchanged body text is not evidence that a toast
            # appeared. Both image dimensions must agree before comparison.
            if not previous.size or float(cv2.absdiff(previous, latest).mean()) < 6:
                continue
        found.add(kind)
    return found


@lru_cache(maxsize=1)
def _templates():
    folder = Path(__file__).resolve().parents[2] / 'assets/images/daily_status'
    return [cv2.imread(str(folder / f'{name}.png'), cv2.IMREAD_GRAYSCALE)
            for name in ('mail_envelope', 'mail_claim_border')]


def mail_page_visible(frame):
    """Require the envelope and the unobscured claim button's left border.

    Neither template contains text. Absolute brightness agreement also rejects
    the dim mailbox behind a reward overlay; shape correlation alone would
    still recognize that background.
    """
    if not isinstance(frame, np.ndarray) or frame.ndim != 3 or frame.shape[2] != 3:
        return False
    if frame.shape[0] < 360 or frame.shape[1] < 640:
        return False
    view = reference_frame(frame, (1920, 1080))
    if view is None:
        return False
    gray = cv2.cvtColor(view, cv2.COLOR_BGR2GRAY)
    # The envelope follows the top-right edge; the claim border follows the
    # bottom-left edge. Extra height/width must not stretch either graphic.
    regions = (((1730, 10, 1820, 85), 'right', 'top'),
               ((275, 968, 348, 1075), 'left', 'bottom'))
    for template, (rect, horizontal, vertical) in zip(_templates(), regions):
        if template is None:
            return False
        x1, y1, x2, y2 = anchored_roi(view, (1920, 1080), rect,
                                     horizontal=horizontal, vertical=vertical)
        crop = gray[y1:y2, x1:x2]
        matched = False
        for scale in (.9, 1., 1.1):
            target = cv2.resize(template, None, fx=scale, fy=scale)
            if crop.shape[0] < target.shape[0] or crop.shape[1] < target.shape[1]:
                continue
            scores = cv2.matchTemplate(crop, target, cv2.TM_CCOEFF_NORMED)
            _, score, _, (x, y) = cv2.minMaxLoc(scores)
            if score < .86:
                continue
            patch = crop[y:y + target.shape[0], x:x + target.shape[1]]
            if float(cv2.absdiff(patch, target).mean()) <= 28:
                matched = True
                break
        if not matched:
            return False
    return True


def _mail_tab_selected(frame, header):
    """PC mailbox with separate 邮件 / 收藏 tabs and one orange underline."""
    height, width = frame.shape[:2]
    for name, x in (('邮件', .824), ('收藏', .930)):
        matches = [box for box in header if normalize_text(box.name) == name]
        if len(matches) != 1:
            return False
        box = matches[0]
        cx = (box.x + box.width / 2) / width
        cy = (box.y + box.height / 2) / height
        if (abs(cx - x) > .018 or abs(cy - .054) > .012
                or not .015 <= box.height / height <= .055
                or not .015 <= box.width / width <= .055):
            return False
        pixels = frame[round(box.y):round(box.y + box.height),
                       round(box.x):round(box.x + box.width)]
        if not pixels.size or (pixels.max(axis=2) < 120).mean() < .10:
            return False
        # A dark tab with white lettering is selected. Confirm the line
        # immediately below it, outside the orange top edge of the screen.
        underlined = has_tab_underline(frame, box)
        if name == '邮件':
            if not underlined or (pixels.min(axis=2) >= 195).mean() < .055:
                return False
        elif underlined or (pixels.min(axis=2) >= 145).mean() < .25:
            return False
    return True


def mail_controls_visible(frame, ocr):
    """Fallback for a changed icon/border. Never read message text here."""
    if (not isinstance(frame, np.ndarray) or frame.dtype != np.uint8
            or frame.ndim != 3 or frame.shape[2] != 3
            or frame.shape[0] < 360 or frame.shape[1] < 640):
        return False
    height, width = frame.shape[:2]
    footer = ocr(.01, .895, .30, .99, frame=frame) or []
    # Static white labels on dark buttons. A reward overlay can leave both
    # names readable but dims the glyphs, so check each button independently.
    for name, x in (('删除已读', .088), ('领取全部', .218)):
        matches = [box for box in footer if normalize_text(box.name) == name]
        if len(matches) != 1:
            return False
        box = matches[0]
        if (abs((box.x + box.width / 2) / width - x) > .018
                or abs((box.y + box.height / 2) / height - .944) > .015
                or not .015 <= box.height / height <= .055
                or not .025 <= box.width / width <= .09):
            return False
        pixels = frame[round(box.y):round(box.y + box.height),
                       round(box.x):round(box.x + box.width)]
        if not pixels.size or (pixels.min(axis=2) >= 195).mean() < .055:
            return False
    header = ocr(.71, .015, .99, .093, frame=frame) or []
    if any(normalize_text(box.name) in ('邮件', '收藏') for box in header):
        return _mail_tab_selected(frame, header)
    return any('邮件最大存放上限' in normalize_text(box.name) for box in header)
