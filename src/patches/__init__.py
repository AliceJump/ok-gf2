"""Startup patches for ok-script 3.x runtime safety and OCR fault tolerance."""

from src.patches.ocr_det_resize_patch import install_ocr_det_resize_patch
from src.patches.ocr_text_fix_patch import install_ocr_text_fix_patch
from src.patches.shutdown_patch import install_shutdown_patch


def install_startup_patches(config=None):
    """Install all idempotent runtime patches."""
    install_ocr_det_resize_patch()
    install_ocr_text_fix_patch()
    install_shutdown_patch()


__all__ = [
    "install_ocr_det_resize_patch",
    "install_ocr_text_fix_patch",
    "install_shutdown_patch",
    "install_startup_patches",
]
