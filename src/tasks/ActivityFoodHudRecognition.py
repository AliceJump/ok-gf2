"""Recognize the activity layer's lower-left cup/cutlery without task input.

The glyphs are blue after the daily tea/meal and gray before it. Background
pixels and the translucent disk are excluded from the shape/color evidence.
"""

from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np


def _food_blue_pixels(frame):
    blue, green, red = cv2.split(frame.astype(np.int16))
    return ((blue >= 145) & (green >= 90) & (blue - green >= 35)
            & (green - red >= 50) & (red <= 110))


@lru_cache(maxsize=2)
def _food_icon_masks(is_drink):
    name = 'drink_active.png' if is_drink else 'meal_active.png'
    path = Path(__file__).resolve().parents[2] / 'assets/images/daily_status' / name
    template = cv2.imread(str(path))
    if template is None:
        return None
    shape = _food_blue_pixels(template).astype(np.uint8)
    if np.count_nonzero(shape) < 80:
        return None
    # Ignore the translucent circle and scene behind it. The glyph and a thin
    # outer contour distinguish a real cup/fork from a gray or blue background.
    outer = cv2.dilate(shape, np.ones((5, 5), np.uint8)) > 0
    inner = cv2.dilate(shape, np.ones((3, 3), np.uint8)) > 0
    return shape > 0, outer & ~inner



def _food_icon_candidates(frame, *, is_drink):
    """Find glyph candidates in scaled bottom-left HUD slots only."""
    masks = _food_icon_masks(is_drink)
    if (masks is None or not isinstance(frame, np.ndarray) or frame.dtype != np.uint8
            or frame.ndim != 3 or frame.shape[2] not in (3, 4)
            or frame.shape[0] < 360 or frame.shape[1] < 640):
        return []
    height, width = frame.shape[:2]
    x = 98 if is_drink else 138
    shape, contour = masks
    sh, sw = shape.shape
    shape_float, contour_float = shape.astype(np.float32), contour.astype(np.float32)
    shape_count, contour_count = int(shape.sum()), int(contour.sum())
    found = {}
    # Search rendered glyph sizes, not an assumed window-to-UI scale. The
    # 36x35 template supplies the unit; X/Y and the bottom/left gaps always use
    # one scale. Only the lower-left quarter can contain these HUD slots.
    # Integer rendered heights cover 720p..4K and independent UI scaling with
    # bounded work; an unrecognized size never triggers a whole-screen search.
    max_scale = min(4., width / (4 * (x + 46)), height / (4 * 114))
    for rendered_height in range(18, min(140, int(sh * max_scale)) + 1):
        scale = rendered_height / sh
        left, right = round(scale * x), round(scale * (x + 46))
        top, bottom = height - round(scale * 114), height - round(scale * 69)
        if right <= left or not 0 <= top < bottom <= height:
            continue
        # Small raster glyphs must keep their actual colored pixels. A second
        # interpolating enlargement blurs the narrow blue fork at 720p; nearest
        # preserves those pixels while still scaling X and Y identically.
        interpolation = cv2.INTER_NEAREST if scale < 1 else cv2.INTER_AREA
        region = cv2.resize(frame[top:bottom, left:right, :3], None,
                            fx=1 / scale, fy=1 / scale, interpolation=interpolation)
        if region.shape[0] < sh or region.shape[1] < sw:
            continue
        low, high = region.min(axis=2), region.max(axis=2)
        gray = (low >= 95) & (high <= 175) & (high.astype(np.int16) - low <= 45)
        for state, colored in (('done', _food_blue_pixels(region)), ('available', gray)):
            colored_count = np.count_nonzero(colored)
            minimum_coverage = .72 if not is_drink and state == 'available' else .82
            if (colored_count < minimum_coverage * shape_count
                    or colored.size - colored_count < .70 * contour_count):
                continue
            # Binary correlations count every candidate's glyph/contour pixels
            # together. Round away floating-point convolution noise before
            # applying the existing coverage thresholds.
            colored_float = colored.astype(np.float32)
            coverage = np.rint(cv2.matchTemplate(colored_float, shape_float,
                                                cv2.TM_CCORR)) / shape_count
            clear_contour = 1 - np.rint(cv2.matchTemplate(colored_float, contour_float,
                                                         cv2.TM_CCORR)) / contour_count
            # The recorded translucent cutlery permits lower coverage only
            # with a very clear outline; its core luminance is still checked.
            normal_shape = (coverage >= .82) & (clear_contour >= .70)
            faint_gray_shape = (not is_drink and state == 'available'
                                and (coverage >= .72) & (clear_contour >= .95))
            ys, xs = np.where(normal_shape | faint_gray_shape)
            for y, x_offset in zip(ys, xs):
                pixels = region[y:y + sh, x_offset:x_offset + sw][shape]
                median = np.median(pixels, axis=0)
                if state == 'done' and (median[0] < 200 or median[1] < 130):
                    continue
                # At 720p the narrow fork's antialiased edges outnumber its
                # solid pixels. Use the brighter glyph core for gray luminance;
                # its shape/contour must already match across the full mask.
                gray_core = float(np.percentile(pixels.mean(axis=1), 75))
                if state == 'available' and not 115 <= gray_core <= 155:
                    continue
                key = (state, rendered_height)
                found[key] = max(found.get(key, 0.), float(clear_contour[y, x_offset]))
    return [(state, size, outline) for (state, size), outline in found.items()]


def _same_hud_scale(first, second):
    # Integer raster sizes can differ by one or two pixels between cup and
    # narrow cutlery. They still have to describe the same UI scale.
    return abs(first[1] - second[1]) <= max(1, .03 * max(first[1], second[1]))


def _food_supported_candidates(candidates, other=()):
    # Searching several scales also exposes more scene texture. A weak outer
    # contour needs independent support from the other HUD glyph at that scale;
    # it cannot turn a gray background patch into availability on its own.
    return [candidate for candidate in candidates
            if candidate[2] >= .90 or any(peer[2] >= .90 and _same_hud_scale(candidate, peer)
                                         for peer in other)]


def _food_candidate_state(candidates):
    states = {candidate[0] for candidate in candidates}
    return states.pop() if len(states) == 1 else 'unknown'


def _read_food_icon(frame, *, is_drink):
    return _food_candidate_state(_food_supported_candidates(
        _food_icon_candidates(frame, is_drink=is_drink)))


def read_food_hud(frame):
    """Return each actual glyph's state; unknown is never completion."""
    tea = _food_icon_candidates(frame, is_drink=True)
    meal = _food_icon_candidates(frame, is_drink=False)
    supported_tea = _food_supported_candidates(tea, meal)
    supported_meal = _food_supported_candidates(meal, tea)
    if supported_tea and supported_meal:
        compatible = [(cup, fork) for cup in supported_tea for fork in supported_meal
                      if _same_hud_scale(cup, fork)]
        supported_tea = [cup for cup, _ in compatible]
        supported_meal = [fork for _, fork in compatible]
    return {'tea': _food_candidate_state(supported_tea),
            'meal': _food_candidate_state(supported_meal)}


def has_food_hud(frame):
    """Both known glyphs must be recognizable at their activity HUD positions."""
    return all(state in ('done', 'available') for state in read_food_hud(frame).values())
