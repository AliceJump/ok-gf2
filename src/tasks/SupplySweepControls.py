"""Read the quantity controls inside an already identified sweep dialog."""

import cv2
import numpy as np


def _button(image, gray, rect, glyph):
    """Match the blue/gray button face and the bar(s) of its light glyph."""
    x, y, w, h = rect
    face = np.median(image[y:y+h, x:x+w], axis=(0, 1))
    if np.max(np.abs(face - (99, 85, 50))) <= 24:
        enabled = True
    elif np.max(np.abs(face - (135, 131, 129))) <= 17:
        enabled = False
    else:
        return None
    ink = gray[y:y+h, x:x+w] > (180 if enabled else 160)
    rows, columns = ink.mean(axis=1), ink.mean(axis=0)
    if glyph == 'A':
        # A separate overline above the two legs of the A.
        if rows[:h//3].max() < .22 or rows[h//2:].max() < .15:
            return None
    elif rows[h//3:2*h//3].max() < .48 or (columns.max() > .42) != (glyph == '+'):
        return None
    return enabled


def sweep_controls(frame, *, with_position=False):
    """Return 'available', 'max', or None for missing/contradictory evidence.

    Set with_position=True to include the normalized center of the A
    button as (state, (x, y)). An unrecognized row still returns None.

    On the PC client the three buttons share a row just below the center.
    Measure slider endpoints from the actual minus/plus spacing. The labels
    and the ticket artwork are deliberately outside the decision.
    """
    if (not isinstance(frame, np.ndarray) or frame.dtype != np.uint8 or frame.ndim != 3
            or frame.shape[2] not in (3, 4) or min(frame.shape[:2]) < 360):
        return None
    height, width = frame.shape[:2]
    scale = min(height, width * .62)
    left, top = round(width / 2 - .36 * scale), round(height / 2 - .025 * scale)
    image = frame[top:round(height / 2 + .065 * scale), left:width-left, :3]
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    contours, _ = cv2.findContours(cv2.inRange(gray, 40, 155), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    buttons = []
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        if (.027 <= h / scale <= .044 and .80 <= w / h <= 2.3
                and cv2.contourArea(contour) >= .78 * w * h):
            buttons.append((x, y, w, h))
    if len(buttons) != 3:
        return None
    buttons.sort()
    centers = [(x + w / 2, y + h / 2) for x, y, w, h in buttons]
    (minus, cy), (plus, py), (all_x, ay) = centers
    span = plus - minus
    if (not .40 * scale < span < .56 * scale
            or abs(minus + .58 * span + left - width / 2) > .04 * span
            or max(abs(py - cy), abs(ay - cy)) > .012 * span
            or not .11 < (all_x - plus) / span < .15
            or any(not .82 < w / h < 1.18 for _, _, w, h in buttons[:2])
            or not 1.7 < buttons[2][2] / buttons[2][3] < 2.3):
        return None
    down, up, all_button = [_button(image, gray, r, g) for r, g in zip(buttons, '-+A', strict=True)]
    if down is None or up is None or not all_button or not (down or up):
        return None

    # The white disk runs from 17.8% to 82.2% of the button separation.
    start, end = minus + .178 * span, minus + .822 * span
    knobs, _ = cv2.findContours(cv2.inRange(gray, 226, 255), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    positions = []
    for knob in knobs:
        x, y, w, h = cv2.boundingRect(knob)
        center = x + w / 2
        if (start - .012 * span < center < end + .012 * span and abs(y + h / 2 - cy) < .01 * span
                and .035 < w / span < .055 and .82 < w / h < 1.18
                and .55 < cv2.contourArea(knob) / (w * h) < .88):
            positions.append(center)
    if len(positions) != 1:
        return None
    knob = positions[0]
    # Exclude the disk, then require a continuous filled/empty track on
    # the respective sides. An ambiguous disabled plus cannot prove MAX.
    track = gray[round(cy - .008 * span):round(cy + .008 * span)].min(axis=0)
    filled = track[round(start):round(knob - .035 * span)]
    empty = track[round(knob + .035 * span):round(end)]
    if ((filled.size and np.mean((filled > 45) & (filled < 125)) < .90)
            or (empty.size and np.mean((empty > 140) & (empty < 194)) < .90)):
        return None
    if not up and abs(knob - end) < .012 * span:
        state = 'max'
    elif up and knob < end - .006 * span and (down or abs(knob - start) < .012 * span):
        state = 'available'
    else:
        return None
    if with_position:
        return state, ((left + all_x) / width, (top + ay) / height)
    return state
