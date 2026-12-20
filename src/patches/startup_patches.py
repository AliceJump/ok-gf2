"""Startup patches entrypoint compatible with external bridges (e.g. ok_bridge.py)."""

from src.patches import install_startup_patches

__all__ = ["install_startup_patches"]
