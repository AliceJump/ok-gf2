"""Resolution-aware feature matching mixin (ported from upstream ok-gf2 / ok-end-field)."""

import cv2

from src.data.FeatureList import FeatureList as fL
from src.image.hsv_config import HSVRange as hR

feature_values = [f.value for f in fL]
_ESC_FEATURE = getattr(fL, "esc", None)


class RuntimeMixin:
    """Resolve feature names by resolution suffix and accept the ``feature=`` alias."""

    def get_feature_by_resolution(self, base_name: str):
        cache_key = (base_name, self.width)
        if not hasattr(self, "_feature_cache"):
            self._feature_cache = {}
        if cache_key in self._feature_cache:
            return self._feature_cache[cache_key]

        if self.width >= 3800:
            suffixes = ("_4k", "_2k", "")
        elif self.width >= 2500:
            suffixes = ("_2k", "_4k", "")
        else:
            suffixes = ("", "_2k", "_4k")

        for suffix in suffixes:
            feature_name = base_name + suffix
            if feature_name in feature_values:
                self._feature_cache[cache_key] = feature_name
                return feature_name

        # Fall back to raw base_name if it isn't in FeatureList enum (e.g. dynamic templates).
        self._feature_cache[cache_key] = base_name
        return base_name

    def find_feature(
        self,
        feature_name=None,
        horizontal_variance=0,
        vertical_variance=0,
        threshold=0,
        use_gray_scale=False,
        x=-1,
        y=-1,
        to_x=-1,
        to_y=-1,
        width=-1,
        height=-1,
        box=None,
        canny_lower=0,
        canny_higher=0,
        frame_processor=None,
        template=None,
        match_method=cv2.TM_CCOEFF_NORMED,
        screenshot=False,
        mask_function=None,
        frame=None,
        limit=0,
        target_height=0,
        feature=None,
    ):
        if feature is not None and feature_name is None:
            feature_name = feature
        if not feature_name:
            raise ValueError("必须提供 feature_name 或 feature 参数")
        if _ESC_FEATURE is not None and (
            feature_name == _ESC_FEATURE or (isinstance(feature_name, (list, tuple)) and _ESC_FEATURE in feature_name)
        ):
            mask_function = self.make_hsv_isolator(hR.WHITE, invert=False)
        if isinstance(feature_name, (list, tuple)):
            feature_name = [self.get_feature_by_resolution(name) for name in feature_name]
        else:
            feature_name = self.get_feature_by_resolution(feature_name)
        return super().find_feature(
            feature_name=feature_name,
            horizontal_variance=horizontal_variance,
            vertical_variance=vertical_variance,
            threshold=threshold,
            use_gray_scale=use_gray_scale,
            x=x,
            y=y,
            to_x=to_x,
            to_y=to_y,
            width=width,
            height=height,
            box=box,
            canny_lower=canny_lower,
            canny_higher=canny_higher,
            frame_processor=frame_processor,
            template=template,
            match_method=match_method,
            screenshot=screenshot,
            mask_function=mask_function,
            frame=frame,
            limit=limit,
            target_height=target_height,
        )

    def find_one(
        self,
        feature_name=None,
        horizontal_variance=0,
        vertical_variance=0,
        threshold=0,
        use_gray_scale=False,
        box=None,
        canny_lower=0,
        canny_higher=0,
        frame_processor=None,
        template=None,
        mask_function=None,
        frame=None,
        match_method=cv2.TM_CCOEFF_NORMED,
        screenshot=False,
        limit=1,
        target_height=0,
        feature=None,
    ):
        if feature is not None and feature_name is None:
            feature_name = feature
        if not feature_name:
            raise ValueError("必须提供 feature_name 或 feature 参数")
        return super().find_one(
            feature_name=feature_name,
            horizontal_variance=horizontal_variance,
            vertical_variance=vertical_variance,
            threshold=threshold,
            use_gray_scale=use_gray_scale,
            box=box,
            canny_lower=canny_lower,
            canny_higher=canny_higher,
            frame_processor=frame_processor,
            template=template,
            mask_function=mask_function,
            frame=frame,
            match_method=match_method,
            screenshot=screenshot,
            limit=limit,
            target_height=target_height,
        )
