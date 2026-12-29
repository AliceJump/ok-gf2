"""Recognize the food HUD or top activity icons without hotkey OCR.

Positive and darkened HUD evidence use the same four local icon silhouettes.
Callers must also reject known overlays; HUD icons alone do not authorize input.
"""

from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from src.tasks.ActivityFoodHudRecognition import has_food_hud
from src.tasks.UiGeometry import anchored_roi, reference_frame


_ICONS = (
    ('exit', (32, 27, 78, 80)),
    ('map', (216, 22, 267, 79)),
    ('archive', (1321, 21, 1376, 80)),
    ('storage', (1514, 18, 1579, 83)),
)


@lru_cache(maxsize=4)
def _icon_template(name):
    path = Path(__file__).resolve().parents[2] / 'assets/images/activity_navigation' / (name + '.png')
    return cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)


def _activity_world_gray(frame):
    if (not isinstance(frame, np.ndarray) or frame.dtype != np.uint8 or frame.ndim != 3
            or frame.shape[2] not in (3, 4) or frame.shape[0] < 360 or frame.shape[1] < 640):
        return None
    normalized = reference_frame(frame, (1920, 1080))
    return cv2.cvtColor(normalized, cv2.COLOR_BGR2GRAY)


def _world_icon_region(gray, rect):
    x1, y1, x2, y2 = rect
    left, top, right, bottom = anchored_roi(
        gray, (1920, 1080), (x1 - 20, y1 - 10, x2 + 20, y2 + 10),
        horizontal='right' if x1 > 960 else 'left')
    return gray[top:bottom, left:right]


def has_activity_world_icons(frame):
    """Accept both food icons, or the existing four top navigation icons."""
    # The bottom cup and cutlery are the primary activity-world evidence.
    # Top icons may change after meals; they must not veto a clear food HUD.
    # Callers still reject known foreground menus/results before authorizing input.
    if has_food_hud(frame):
        return True
    gray = _activity_world_gray(frame)
    if gray is None:
        return False
    for name, (x1, y1, x2, y2) in _ICONS:
        template = _icon_template(name)
        if template is None:
            return False
        region = _world_icon_region(gray, (x1, y1, x2, y2))
        if region.shape[0] < template.shape[0] or region.shape[1] < template.shape[1]:
            return False
        expected = template >= 190
        if np.count_nonzero(expected) < 100:
            return False
        # Match the bright icon silhouette, not the scene visible behind it.
        # The aquarium behind the map changes as the character moves; its
        # gray gradients are not part of the HUD and must not lower its score.
        result = cv2.matchTemplate((region >= 190).astype(np.uint8),
                                   expected.astype(np.uint8), cv2.TM_CCOEFF_NORMED)
        _, score, _, (x, y) = cv2.minMaxLoc(result)
        if not np.isfinite(score) or score < .86:
            return False
        candidate = region[y:y + template.shape[0], x:x + template.shape[1]]
        bright = candidate >= 190
        # Correlation alone accepts a darkened modal background. Require the
        # actual bright icon pixels and their silhouette as separate evidence.
        if float(candidate[expected].mean()) < .93 * float(template[expected].mean()):
            return False
        union = np.count_nonzero(expected | bright)
        overlap = np.count_nonzero(expected & bright) / max(1, union)
        if overlap < .75:
            return False
    return True


def has_dimmed_activity_world_icons(frame):
    """Veto retained hotkey OCR only when all four known icons are darkened.

    A missing layout or frame supplies no negative evidence. This detector
    never authorizes world state and never uses overall scene brightness.
    """
    gray = _activity_world_gray(frame)
    if gray is None:
        return False
    for name, (x1, y1, x2, y2) in _ICONS:
        template = _icon_template(name)
        if template is None:
            return False
        expected = template >= 190
        if np.count_nonzero(expected) < 100:
            return False
        region = _world_icon_region(gray, (x1, y1, x2, y2))
        if region.shape[0] < template.shape[0] or region.shape[1] < template.shape[1]:
            return False
        # Only the local peak supplies a candidate attenuation. The actual
        # icon silhouette and its measured pixels must independently agree.
        scale = float(region.max()) / float(template[expected].max())
        if not .15 <= scale < .93:
            return False
        threshold = 190 * scale
        result = cv2.matchTemplate((region >= threshold).astype(np.uint8),
                                   expected.astype(np.uint8), cv2.TM_CCOEFF_NORMED)
        _, score, _, (x, y) = cv2.minMaxLoc(result)
        if not np.isfinite(score) or score < .86:
            return False
        candidate = region[y:y + template.shape[0], x:x + template.shape[1]]
        bright = candidate >= threshold
        union = np.count_nonzero(expected | bright)
        if np.count_nonzero(expected & bright) / max(1, union) < .75:
            return False
        attenuation = float(candidate[expected].mean()) / float(template[expected].mean())
        if not .15 <= attenuation < .93:
            return False
    return True
