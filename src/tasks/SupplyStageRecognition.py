"""A local checkmark prioritizes a stage; the game confirms sweepability.

Use a label-relative search and uniformly scale the recorded glyph. Neither
the chapter's AF/IF prefix nor a fixed screen resolution defines completion.
"""

from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np


@lru_cache(maxsize=2)
def _check_template(skin='synapse'):
    name = 'heatdeath_completed_check.png' if skin == 'heatdeath' else 'completed_check.png'
    path = Path(__file__).resolve().parents[2] / 'assets/images/activity_supply' / name
    return cv2.imread(str(path), cv2.IMREAD_COLOR)


@lru_cache(maxsize=160)
def _check_stencil(skin, size):
    template = _check_template(skin)
    if template is None:
        return None
    gray = cv2.cvtColor(template, cv2.COLOR_BGR2GRAY)
    height, width = gray.shape
    yy, xx = np.ogrid[:height, :width]
    inside = ((xx - width / 2) ** 2 + (yy - height / 2) ** 2
              < (min(width, height) * 11 / 26) ** 2)
    tick = ((gray > 215) & inside).astype(np.uint8) * 255
    neighborhood = cv2.dilate(tick, np.ones((3, 3), np.uint8))
    return (cv2.resize(tick, (size, size), interpolation=cv2.INTER_AREA),
            cv2.resize(neighborhood * inside, (size, size), interpolation=cv2.INTER_NEAREST))


def completed_check(frame, box, *, skin='synapse'):
    if skin == 'auto':
        return (completed_check(frame, box, skin='synapse')
                or completed_check(frame, box, skin='heatdeath'))
    if (not isinstance(frame, np.ndarray) or frame.ndim != 3 or frame.dtype != np.uint8
            or box.height <= 0 or box.width <= 0):
        return None
    unit = box.height / 22
    left = max(0, round(box.x + box.width * .5 - 19 * unit))
    right = min(frame.shape[1], round(box.x + box.width + 75 * unit))
    top = max(0, round(box.y - 65 * unit))
    bottom = min(frame.shape[0], round(box.y + 5 * unit))
    crop = frame[top:bottom, left:right, :3]
    if not crop.size:
        return None
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    best = None
    minimum = max(10, round(box.height * (.75 if skin == 'heatdeath' else .65)))
    for size in range(minimum, max(minimum + 1, round(38 * unit))):
        if min(crop.shape[:2]) < size:
            continue
        stencil = _check_stencil(skin, size)
        if stencil is None:
            return None
        target, mask = stencil
        scores = cv2.matchTemplate(gray, target, cv2.TM_CCOEFF_NORMED, mask=mask)
        scores = np.abs(np.nan_to_num(scores, nan=0, posinf=0, neginf=0))
        _, score, _, (x, y) = cv2.minMaxLoc(scores)
        if not (.78 if skin == 'heatdeath' else .74) <= score <= 1.01:
            continue
        if float(gray[y:y+size, x:x+size][mask != 0].std()) < 10:
            continue
        candidate = (score, left+x+size/2, top+y+size/2, size)
        if best is None or score > best[0]:
            best = candidate
    return best[1:] if best else None


@lru_cache(maxsize=1)
def _selected_template():
    path = Path(__file__).resolve().parents[2] / 'assets/images/activity_supply/selected_chevrons.png'
    return cv2.imread(str(path), cv2.IMREAD_COLOR)


def selected_pointer(frame, box):
    """The local double chevron and its own gold card border mark selection.

    Find the glyph at uniform sizes around this label, then require a long
    horizontal gold border below that very pointer and over this label. A
    completion tick, orange wallpaper or another card cannot provide it.
    """
    if (not isinstance(frame, np.ndarray) or frame.ndim != 3 or frame.dtype != np.uint8
            or box.width <= 0 or box.height <= 0):
        return False
    template = _selected_template()
    if template is None:
        return False
    unit = box.height / 28
    cx, cy = box.x + box.width / 2, box.y + box.height / 2
    left = max(0, round(cx - 180 * unit))
    right = min(frame.shape[1], round(cx + 90 * unit))
    top = max(0, round(cy - 190 * unit))
    bottom = min(frame.shape[0], round(cy - 30 * unit))
    crop = frame[top:bottom, left:right, :3]
    if not crop.size:
        return False
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    for height in range(max(14, round(box.height * .65)), max(15, round(box.height * 2.4))):
        width = round(height * template.shape[1] / template.shape[0])
        if height > crop.shape[0] or width > crop.shape[1]:
            continue
        target = cv2.resize(template, (width, height), interpolation=cv2.INTER_AREA)
        scores = cv2.matchTemplate(gray, cv2.cvtColor(target, cv2.COLOR_BGR2GRAY), cv2.TM_CCOEFF_NORMED)
        _, score, _, (x, y) = cv2.minMaxLoc(scores)
        if score < .88:
            continue
        patch = crop[y:y + height, x:x + width]
        hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
        gold = cv2.inRange(hsv, (12, 40, 170), (42, 255, 255)) > 0
        if gold.mean() < .30:
            continue
        normalized = cv2.resize(cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY),
                                (template.shape[1], template.shape[0]), interpolation=cv2.INTER_AREA)
        if cv2.Laplacian(normalized, cv2.CV_64F).var() < 150:
            continue
        pointer_x, pointer_bottom = left + x + width / 2, top + y + height
        # The top border sits below the pointer, above the same stage label.
        # Derive this search from the observed pointer size, not screen width.
        bx1, bx2 = max(0, round(pointer_x - 5 * height)), min(frame.shape[1], round(pointer_x + 5 * height))
        by1, by2 = max(0, round(pointer_bottom + .60 * height)), min(frame.shape[0], round(pointer_bottom + 1.20 * height))
        border = frame[by1:by2, bx1:bx2, :3]
        if not border.size:
            continue
        hsv = cv2.cvtColor(border, cv2.COLOR_BGR2HSV)
        gold = cv2.inRange(hsv, (12, 35, 180), (42, 255, 255))
        # Sparks grow from the active border; isolate its horizontal stroke
        # before measuring thickness rather than treating sparks as a bar.
        gold = cv2.morphologyEx(gold, cv2.MORPH_OPEN,
                                np.ones((1, max(3, round(2 * height))), np.uint8))
        _, _, stats, _ = cv2.connectedComponentsWithStats(gold, 8)
        for bx, by, bw, bh, area in stats[1:]:
            if (bw >= 4 * height and max(1, round(.035 * height)) <= bh <= .30 * height
                    and area >= 5 * height and bx1 + bx <= min(pointer_x, cx)
                    and bx1 + bx + bw >= max(pointer_x, cx)):
                return True
    return False


def stage_label_enabled(frame, box):
    """Bright stage label versus the grey locked label; not a clear signal."""
    if not isinstance(frame, np.ndarray) or frame.ndim != 3:
        return False
    x1, y1 = max(0, int(box.x)), max(0, int(box.y))
    x2, y2 = min(frame.shape[1], int(box.x+box.width)), min(frame.shape[0], int(box.y+box.height))
    crop = frame[y1:y2, x1:x2, :3]
    if not crop.size:
        return False
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    return float(((hsv[:, :, 1] < 80) & (hsv[:, :, 2] > 185)).mean()) > .10
