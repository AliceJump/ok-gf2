"""Re-read small controls from the current frame and restore screen coordinates."""

import cv2
import numpy as np
from ok import Box


def enlarged_region(task, region, *, scale=2):
    frame = getattr(task, 'frame', None)
    if (not isinstance(frame, np.ndarray) or frame.ndim != 3
            or frame.shape[:2] != (task.height, task.width)):
        return []
    x1, y1, x2, y2 = (round(region[0] * task.width), round(region[1] * task.height),
                      round(region[2] * task.width), round(region[3] * task.height))
    crop = frame[y1:y2, x1:x2]
    if not crop.size or float(crop.std()) < 3:
        return []
    # SDK target_height only downsizes; it cannot magnify the small glyphs.
    enlarged = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    local = task.ocr(frame=enlarged) or []
    return [Box(x1 + box.x / scale, y1 + box.y / scale, box.width / scale, box.height / scale,
                name=box.name, confidence=box.confidence)
            for box in local
            if 0 <= box.x < box.x + box.width <= enlarged.shape[1]
            and 0 <= box.y < box.y + box.height <= enlarged.shape[0]]


def replace_region(boxes, local, region, width, height):
    """Avoid counting full-frame and local readings of one control twice."""
    return [box for box in boxes
            if not (region[0] <= (box.x + box.width / 2) / width <= region[2]
                    and region[1] <= (box.y + box.height / 2) / height <= region[3])] + local
