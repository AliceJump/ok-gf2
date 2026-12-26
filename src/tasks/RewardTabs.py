"""The orange selection line shared by the PC mailbox and gift tabs."""

import cv2
import numpy as np


def has_tab_underline(frame, box):
    if (not isinstance(frame, np.ndarray) or frame.dtype != np.uint8
            or frame.ndim != 3 or frame.shape[2] != 3):
        return False
    height, width = frame.shape[:2]
    cx, cy = box.x + box.width / 2, box.y + box.height / 2
    # Both controls have a line ~2% of the client height below the label.
    # Require a continuous horizontal run, not a badge or a single glyph.
    top, bottom = round(cy + .012 * height), round(cy + .032 * height)
    left, right = round(cx - .032 * width), round(cx + .032 * width)
    if not (0 <= left < right <= width and 0 <= top < bottom <= height):
        return False
    orange = cv2.inRange(frame[top:bottom, left:right], (0, 65, 200), (90, 160, 255))
    return bool(((orange > 0).mean(axis=1) >= .75).any())
