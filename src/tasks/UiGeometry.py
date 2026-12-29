"""Aspect-preserving reference views for PC UI graphics.

Reference sizes describe the captured assets, not a required game resolution.
Extra width or height stays in the view; callers anchor their search areas to
the relevant screen edge or to a currently recognized control.
"""

import cv2
import numpy as np


def reference_frame(frame, reference_size):
    """Return a uniformly scaled BGR view, retaining the source aspect ratio."""
    if (not isinstance(frame, np.ndarray) or frame.dtype != np.uint8
            or frame.ndim != 3 or frame.shape[2] not in (3, 4)
            or min(frame.shape[:2]) == 0):
        return None
    reference_width, reference_height = reference_size
    if min(reference_width, reference_height) <= 0:
        raise ValueError('Reference dimensions must be positive')
    height, width = frame.shape[:2]
    scale = min(width / reference_width, height / reference_height)
    image = frame[:, :, :3]
    if scale == 1:
        return image
    return cv2.resize(image, None, fx=1 / scale, fy=1 / scale,
                      interpolation=cv2.INTER_AREA)


def anchored_roi(view, reference_size, rect, *, horizontal='left', vertical='top'):
    """Place a reference search rectangle in an aspect-preserving view."""
    height, width = view.shape[:2]
    reference_width, reference_height = reference_size
    offsets = {'left': 0, 'center': (width - reference_width) / 2,
               'right': width - reference_width}
    vertical_offsets = {'top': 0, 'center': (height - reference_height) / 2,
                        'bottom': height - reference_height}
    if horizontal not in offsets or vertical not in vertical_offsets:
        raise ValueError('Unknown UI anchor')
    dx, dy = offsets[horizontal], vertical_offsets[vertical]
    x1, y1, x2, y2 = rect
    return (max(0, min(width, round(x1 + dx))),
            max(0, min(height, round(y1 + dy))),
            max(0, min(width, round(x2 + dx))),
            max(0, min(height, round(y2 + dy))))
