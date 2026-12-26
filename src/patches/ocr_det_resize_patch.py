"""Anti-aliased downscaling patch for onnxocr text detector (4K / HiDPI OCR fix).

Upstream onnxocr's DetResizeForTest.resize_image_type0 calls cv2.resize() with
default cv2.INTER_LINEAR. Downscaling a 4K frame (3838x2133 -> 960, ~4x) with
bilinear interpolation aliases thin strokes (e.g. choice digit '1') out of
existence and merges adjacent icon edges into text (e.g. '⟳ 自动跳过' -> 'C自动跳过').

Switching downscaling to cv2.INTER_AREA preserves thin strokes and sharp icon
boundaries for the detector while keeping the recognizer's native 4K crops intact.
"""

from __future__ import annotations

import cv2

_PATCH_INSTALLED = False


def make_area_det_resize(original_resize):
    """Wrap DetResizeForTest.resize_image_type0 to use INTER_AREA when shrinking."""

    def patched_resize_image_type0(self, img):
        limit_side_len = self.limit_side_len
        h, w, _c = img.shape

        if self.limit_type == "max":
            ratio = float(limit_side_len) / max(h, w) if max(h, w) > limit_side_len else 1.0
        elif self.limit_type == "min":
            ratio = float(limit_side_len) / min(h, w) if min(h, w) < limit_side_len else 1.0
        elif self.limit_type == "resize_long":
            ratio = float(limit_side_len) / max(h, w)
        else:
            return original_resize(self, img)

        resize_h = max(int(round(int(h * ratio) / 32) * 32), 32)
        resize_w = max(int(round(int(w * ratio) / 32) * 32), 32)

        if resize_h <= 0 or resize_w <= 0:
            return original_resize(self, img)

        interpolation = cv2.INTER_AREA if (resize_h < h or resize_w < w) else cv2.INTER_LINEAR
        resized = cv2.resize(img, (resize_w, resize_h), interpolation=interpolation)
        ratio_h = resize_h / float(h)
        ratio_w = resize_w / float(w)
        return resized, [ratio_h, ratio_w]

    patched_resize_image_type0._ok_gf2_area_det_resize = True
    return patched_resize_image_type0


def install_ocr_det_resize_patch() -> bool:
    """Install the idempotent INTER_AREA downscaling patch on onnxocr DetResizeForTest."""
    global _PATCH_INSTALLED
    if _PATCH_INSTALLED:
        return True
    try:
        from onnxocr.operators import DetResizeForTest
    except Exception:
        return False

    current = getattr(DetResizeForTest, "resize_image_type0", None)
    if current is None:
        return False
    if getattr(current, "_ok_gf2_area_det_resize", False):
        _PATCH_INSTALLED = True
        return True

    DetResizeForTest.resize_image_type0 = make_area_det_resize(current)
    _PATCH_INSTALLED = True
    return True
