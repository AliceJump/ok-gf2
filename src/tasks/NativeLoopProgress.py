"""Read-only evidence for a native loop that has stopped making progress.

The caller owns OCR, cancellation and navigation. A long battle alone is never
failure: five complete minute intervals must retain both the scene and every
visible OCR number at the same location before this tracker reports a stall.
"""

import math
import re
import unicodedata

import cv2
import numpy as np


class NativeLoopProgressTracker:
    sample_interval = 60.0
    maximum_sample_gap = 90.0
    minimum_duration = 300.0
    minimum_samples = 6
    similarity_threshold = 0.90
    number_position_tolerance = 0.01

    def __init__(self):
        self.reset()

    def reset(self):
        self._last_sample_at = None
        self._baseline_at = None
        self._baseline_scene = None
        self._previous_scene = None
        self._baseline_numbers = ()
        self._previous_numbers = ()
        self._frame_shape = None
        self._sample_count = 0
        self._stalled = False
        self._evidence = self._make_evidence('reset')

    @property
    def evidence(self):
        """A snapshot suitable for logging; no image buffers are exposed."""
        return dict(self._evidence)

    def due(self, now):
        """Allow callers to avoid fetching a costly full frame between samples."""
        return (self._last_sample_at is None or now < self._last_sample_at
                or now - self._last_sample_at >= self.sample_interval)

    def _make_evidence(self, reason, *, similarity=None, baseline_similarity=None):
        return {
            'reason': reason,
            'elapsed': (0.0 if self._baseline_at is None else
                        self._last_sample_at - self._baseline_at),
            'sample_count': self._sample_count,
            'similarity': similarity,
            'baseline_similarity': baseline_similarity,
            'numbers': self._previous_numbers,
            'sampled_at': self._last_sample_at,
        }

    @staticmethod
    def _scene(frame):
        if (not isinstance(frame, np.ndarray) or frame.dtype != np.uint8
                or frame.ndim != 3 or frame.shape[2] not in (3, 4)
                or frame.shape[0] < 180 or frame.shape[1] < 320):
            return None
        gray = cv2.GaussianBlur(cv2.resize(
            cv2.cvtColor(frame[:, :, :3], cv2.COLOR_BGR2GRAY), (320, 180)), (3, 3), 0)
        # Fixed outer HUD must not dominate the comparison of an active battle.
        scene = gray[round(.18 * 180):round(.85 * 180),
                     round(.12 * 320):round(.88 * 320)].astype(np.float32)
        if float(scene.std()) < 6 or float(cv2.Laplacian(scene, cv2.CV_32F).var()) < 20:
            return None
        return scene

    @staticmethod
    def _numbers(boxes, width, height):
        """Keep all numeric tokens, including resources, damage, HP and speed.

        Their position is estimated within each OCR box; an OCR merge or split
        can therefore reset evidence conservatively rather than hide a change.
        """
        numbers = []
        for box in boxes:
            value = unicodedata.normalize('NFKC', getattr(box, 'name', '') or '')
            matches = list(re.finditer(r'\d+(?:[.,:/]\d+)*', value))
            if not matches:
                continue
            try:
                x, y, w, h = (float(getattr(box, key)) for key in ('x', 'y', 'width', 'height'))
            except (TypeError, ValueError, AttributeError):
                # A number with no usable position defeats the all-numbers
                # requirement; ignoring it would be false evidence of a stall.
                return ()
            if not all(math.isfinite(item) for item in (x, y, w, h)) or w <= 0 or h <= 0:
                return ()
            for match in matches:
                cx = (x + w * (match.start() + match.end()) / (2 * len(value))) / width
                cy = (y + h / 2) / height
                if not (0 <= cx <= 1 and 0 <= cy <= 1):
                    return ()
                numbers.append((match.group(), round(cx, 5), round(cy, 5)))
        return tuple(sorted(numbers, key=lambda item: (item[2], item[1], item[0])))

    @classmethod
    def _same_numbers(cls, previous, current):
        if not previous or len(previous) != len(current):
            return False
        # One-to-one matching matters for repeated numbers: one OCR box cannot
        # stand in for two unchanged values. Match both axes within 1% screen.
        candidates = [
            [index for index, second in enumerate(current)
             if first[0] == second[0]
             and abs(first[1] - second[1]) <= cls.number_position_tolerance
             and abs(first[2] - second[2]) <= cls.number_position_tolerance]
            for first in previous
        ]
        assigned = {}

        def assign(index, seen):
            for candidate in candidates[index]:
                if candidate in seen:
                    continue
                seen.add(candidate)
                if candidate not in assigned or assign(assigned[candidate], seen):
                    assigned[candidate] = index
                    return True
            return False

        return all(assign(index, set()) for index in range(len(previous)))

    @staticmethod
    def _similarity(first, second):
        return float(cv2.matchTemplate(first, second, cv2.TM_CCOEFF_NORMED)[0, 0])

    def _restart(self, scene, numbers, now, frame_shape, reason):
        self._baseline_at = now
        self._last_sample_at = now
        self._baseline_scene = scene
        self._previous_scene = scene
        self._baseline_numbers = numbers
        self._previous_numbers = numbers
        self._frame_shape = frame_shape
        self._sample_count = 1
        self._stalled = False
        self._evidence = self._make_evidence(reason)

    def observe(self, frame, boxes, now):
        """True only after >=5 sampled minutes of unchanged scene and numbers."""
        if not self.due(now):
            return self._stalled
        previous_time = self._last_sample_at
        scene = self._scene(frame)
        numbers = () if scene is None else self._numbers(boxes or (), frame.shape[1], frame.shape[0])
        if scene is None or not numbers:
            self.reset()
            self._last_sample_at = now
            self._evidence = self._make_evidence('invalid_frame' if scene is None else 'missing_numbers')
            return False
        if self._baseline_scene is None:
            self._restart(scene, numbers, now, frame.shape, 'baseline')
            return False
        if now < previous_time or now - previous_time > self.maximum_sample_gap:
            self._restart(scene, numbers, now, frame.shape, 'sampling_gap')
            return False
        if frame.shape != self._frame_shape:
            self._restart(scene, numbers, now, frame.shape, 'frame_size_changed')
            return False
        if (not self._same_numbers(self._previous_numbers, numbers)
                or not self._same_numbers(self._baseline_numbers, numbers)):
            self._restart(scene, numbers, now, frame.shape, 'numbers_changed')
            return False
        similarity = self._similarity(self._previous_scene, scene)
        baseline_similarity = self._similarity(self._baseline_scene, scene)
        if not (similarity > self.similarity_threshold and baseline_similarity > self.similarity_threshold):
            self._restart(scene, numbers, now, frame.shape, 'scene_changed')
            self._evidence.update(similarity=similarity, baseline_similarity=baseline_similarity)
            return False
        self._previous_scene = scene
        self._previous_numbers = numbers
        self._last_sample_at = now
        self._sample_count += 1
        self._stalled = (self._sample_count >= self.minimum_samples
                         and now - self._baseline_at >= self.minimum_duration)
        self._evidence = self._make_evidence('stalled' if self._stalled else 'unchanged',
                                             similarity=similarity, baseline_similarity=baseline_similarity)
        return self._stalled
