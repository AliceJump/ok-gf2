"""Use ALL when the event list has tickets. Check the maximum in the
preparation dialog, then verify settlement and two clean zero-ticket frames.
"""

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import re
import time

import cv2
import numpy as np
from ok import Box

from src.tasks.SupplyEntrySelection import select_supply_entry
from src.tasks.LocalOcr import enlarged_region, replace_region
from src.tasks.FixedText import fixed_pattern, fixed_text_matches, normalize_text
from src.tasks.UiGeometry import reference_frame
from src.tasks.SupplyStageRecognition import completed_check, selected_pointer, stage_label_enabled
from src.tasks.SupplyBattleMixin import SupplyBattleMixin
from src.tasks.SupplyModeNavigation import adjacent_supply_tab
from src.tasks.SupplySweepControls import sweep_controls


STAGE_RE = re.compile(r'^(?=[A-Z]|1-)(?:([A-Z]{1,6})-)?(\d+)-(\d+)$')
AUTO_EVENT_NAME = '自动识别主页主活动'
SYNAPSE_NAME = '静默突触'
LEGACY_NAME = '金翅雀与橄榄枝'
HEATDEATH_NAME = '热寂悖论'
SUPPORTED_EVENT_NAMES = (SYNAPSE_NAME, LEGACY_NAME, HEATDEATH_NAME)
EVENT_TITLE_RE = re.compile(r'[\u4e00-\u9fff][\u4e00-\u9fff·・•()!]{1,23}')
EVENT_CARD_STATES = ('开启中', '已结束', '未开启', '即将开启')
OPEN_EVENT_CARD = '开启中活动卡'


@dataclass(frozen=True)
class _MenuEvent:
    left: float
    art: bytes | None

    def matches(self, other):
        if self.art is None or other.art is None or abs(self.left - other.left) > .015:
            return False
        previous = np.frombuffer(self.art, dtype=np.uint8).astype(np.int16)
        current = np.frombuffer(other.art, dtype=np.uint8).astype(np.int16)
        return float(np.abs(previous - current).mean()) <= 12


def _supported_event_name(text):
    names = [name for name in SUPPORTED_EVENT_NAMES if fixed_text_matches(text, name)]
    return names[0] if len(names) == 1 else None


def _chapter_title(text):
    # PP-OCRv6 can read the left radical of 轨 twice in this small header.
    # Keep the full chapter suffix for both mode changes and reward re-entry.
    return re.sub(r'^天命终车轨(?=·.+$)', '天命终轨', normalize_text(text))


@lru_cache(maxsize=4)
def _supply_template(name):
    path = Path(__file__).resolve().parents[2] / 'assets/images/activity_supply' / (name + '.png')
    return cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)


def _supply_graphics_view(frame):
    """Keep small captures native; enlarging them cannot restore icon detail."""
    if (not isinstance(frame, np.ndarray) or frame.dtype != np.uint8
            or frame.ndim != 3 or frame.shape[2] not in (3, 4)
            or min(frame.shape[:2]) == 0):
        return None, 1.
    height, width = frame.shape[:2]
    scale = min(width / 1918, height / 1053)
    if scale < 1:
        return frame[:, :, :3], scale
    return reference_frame(frame, reference_size=(1918, 1053)), 1.


def _supply_scaled_template(template, scale):
    if template is None or scale == 1:
        return template
    return cv2.resize(template, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)


class ActivitySupplyMixin(SupplyBattleMixin):
    supply_timeout = 150
    supply_max_frames = 100

    def _supply_find(self, boxes, pattern, region=(0, 0, 1, 1), *, exact=False):
        match = re.fullmatch if exact else re.search
        if not exact and isinstance(pattern, str) and re.fullmatch(r'[\u4e00-\u9fff]+(?:\|[\u4e00-\u9fff]+)*', pattern):
            pattern = fixed_pattern(*pattern.split('|'))
        return [box for box in boxes
                if match(pattern, normalize_text(box.name))
                and region[0] <= (box.x + box.width / 2) / self.width <= region[2]
                and region[1] <= (box.y + box.height / 2) / self.height <= region[3]]

    def _supply_number(self, boxes, region, *, cost=False):
        pattern = r'消耗[-－—:：]?(\d+)' if cost else r'(\d+)'
        found = self._supply_find(boxes, pattern, region, exact=True)
        if len(found) == 1:
            number = int(re.fullmatch(pattern, normalize_text(found[0].name))[1])
            return number if 0 <= number <= 99 else None
        if cost and not found and len(self._supply_find(boxes, '消耗', region)) == 1:
            return self._supply_number(boxes, region)
        return None

    def _supply_synapse_entry(self, boxes):
        """A chapter is a supply entry only when its own progress includes 物资."""
        progress = self._supply_find(boxes, r'.*物资.*', (.02, .78, .98, .995))
        # Read labels beside each supply progress row; chapter names and their
        # suffixes are not an availability list or a priority rule.
        labels = self._supply_find(boxes, r'(?=.*[\u4e00-\u9fff])[^%]+', (.02, .73, .98, .98))
        labels = [box for box in labels if not re.search(
            r'物资|剧情|未开|未开放|已结束|开启中|即将', re.sub(r'\s+', '', box.name))]
        candidates = []
        for label in progress:
            x, y = label.x + label.width / 2, label.y + label.height / 2
            nearby = [chapter for chapter in labels
                      if abs(chapter.x + chapter.width / 2 - x) / self.width <= .10
                      and 0 <= (y - chapter.y - chapter.height / 2) / self.height <= .075]
            if nearby:
                nearest = min(nearby, key=lambda box: (
                    ((box.x + box.width / 2 - x) / self.width) ** 2
                    + ((box.y + box.height / 2 - y) / self.height) ** 2))
                if nearest not in candidates:
                    candidates.append(nearest)
        # Recovery returns to the same selected chapter, including after a
        # sweep. It cannot switch chapters and spend a second batch of tickets.
        chosen = getattr(self, '_supply_chapter_name', None)
        if chosen:
            candidates = [box for box in candidates if _chapter_title(box.name) == chosen]
        return select_supply_entry(boxes, self.width, self.height, candidates=candidates)

    def _supply_chapter_header(self, boxes):
        chosen = getattr(self, '_supply_chapter_name', None)
        if not chosen:
            return []
        return [box for box in self._supply_find(boxes, r'.+', (.40, .015, .60, .06))
                if _chapter_title(box.name) == chosen]

    def _supply_mode_entry(self, boxes):
        # Exclude the mode header; the selector ignores progress, descriptions
        # and shops, and associates dates/closed labels with nearby buttons.
        body = [box for box in boxes if (box.y + box.height / 2) / self.height >= .12]
        return select_supply_entry(body, self.width, self.height)

    def _supply_overview_name(self, boxes):
        titles = self._supply_find(boxes, EVENT_TITLE_RE, (.02, .12, .35, .23), exact=True)
        expiry = self._supply_find(boxes, r'活动结束时间[:：].+', (0, .20, .40, .30))
        if len(titles) == len(expiry) == 1:
            return _supported_event_name(titles[0].name) or normalize_text(titles[0].name)
        return None

    def _supply_overview_layout(self, boxes):
        direct = (len(self._supply_find(boxes, r'活动结束时间[:：].+', (0, .20, .40, .30))) == 1
                  and bool(self._supply_find(boxes, '挑战模式|物资模式|剧情模式', (.02, .73, .99, .99))))
        chapter = (len(self._supply_find(boxes, r'活动时间.*\d{4}.*', (.65, .01, .93, .07))) == 1
                   and bool(self._supply_find(boxes, r'物资.*\d+%', (.02, .78, .98, .995))))
        if direct != chapter:
            return 'event' if direct else 'synapse_event'
        return None

    def _supply_chapter_mode_entry(self, boxes):
        """Prefer visible 物资; only infer its neighbour on a verified story page."""
        if (len(self._supply_chapter_header(boxes)) != 1
                or len(self._supply_find(boxes, '剧情模式', (.4, .04, .6, .11))) != 1
                or self._supply_find(boxes, '物资模式', (.4, .04, .6, .11))
                or self.has_recovery_popup(boxes)
                or self._supply_find(boxes, '确认|确定|取消|获得道具|获得奖励', (.2, .12, .8, .9))):
            return None

        def unavailable(reading):
            # A chapter has one mode-tab pair. Retain even a full-frame-only
            # closed badge when a later crop recovers the missing tab text.
            return self._supply_find(reading, '未开|未解锁|已结束', (.80, .84, 1, 1))

        if unavailable(boxes):
            return None
        supplies = self._supply_mode_entry(boxes)
        if supplies is not None:
            return supplies
        region = (.80, .90, .99, .99)
        cropped = self.ocr(box=self.box_of_screen(*region), target_height=1080) or []
        if unavailable(cropped):
            return None
        supplies = self._supply_mode_entry(replace_region(boxes, cropped, region, self.width, self.height))
        if supplies is not None:
            return supplies
        local = enlarged_region(self, (.90, .90, .99, .99))
        if unavailable(local):
            return None
        supplies = self._supply_mode_entry(local)
        if supplies is not None:
            return supplies
        readings = (local, cropped, boxes)
        # Seeing 物资 anywhere in these tab observations means it was not
        # simply invisible; do not override a closed/ambiguous entry selector.
        all_boxes = [box for reading in readings for box in reading]
        if (self._supply_find(all_boxes, '物资', (0, .12, 1, 1))
                or self._supply_find(all_boxes, '未开|未解锁|已结束', (.80, .84, 1, 1))):
            return None
        for reading in readings:
            neighbour = adjacent_supply_tab(reading, self.width, self.height)
            if neighbour is not None:
                return neighbour
        # Only when even 剧情 was missed, widen the same-frame crop to include
        # its anchor. No threshold or tab colour is required.
        wide = enlarged_region(self, region)
        if unavailable(wide):
            return None
        supplies = self._supply_mode_entry(wide)
        if supplies is not None:
            return supplies
        return adjacent_supply_tab(wide, self.width, self.height)

    def _supply_read_chapter_header(self, boxes):
        if not getattr(self, '_supply_chapter_name', None):
            return boxes
        region = (.40, .015, .60, .11)
        modes = self._supply_find(boxes, '剧情模式|物资模式', (.4, .04, .6, .11))
        if len(self._supply_chapter_header(boxes)) == len(modes) == 1:
            return boxes
        local = enlarged_region(self, region)
        # Never infer a chapter from its event prefix or from the mode alone.
        if (len(self._supply_chapter_header(local)) == 1
                and len(self._supply_find(local, '剧情模式|物资模式', (.4, .04, .6, .11))) == 1):
            return replace_region(boxes, local, region, self.width, self.height)
        return boxes

    def _supply_read_mode_header(self, boxes):
        """Read the shared mode label even over an event's patterned logo."""
        modes = self._supply_find(boxes, '物资模式|剧情模式', (.4, .04, .6, .11))
        if modes:
            # A contradictory or duplicated observation is not a missing title.
            return boxes
        region = (.44, .015, .56, .12)
        local = enlarged_region(self, region)
        if len(self._supply_find(local, '物资模式|剧情模式', (.4, .04, .6, .11))) == 1:
            return replace_region(boxes, local, region, self.width, self.height)
        return boxes

    def _supply_banner(self, boxes):
        """Only known banners authorize entry, including two OCR text lines."""
        region = (0.025, 0.10, 0.18, 0.30)
        labels = self._supply_find(boxes, r'[\u4e00-\u9fff]+', region)
        found = []
        for name in SUPPORTED_EVENT_NAMES:
            found.extend(box for box in labels if fixed_text_matches(box.name, name))
            for first in labels:
                for second in labels:
                    if first is second:
                        continue
                    if fixed_text_matches(first.name, name) or fixed_text_matches(second.name, name):
                        continue
                    joined = normalize_text(first.name + second.name)
                    # Wrapped lines must share a left edge and be adjacent;
                    # different banners must never combine into a name.
                    gap = second.y - (first.y + first.height)
                    if (fixed_text_matches(joined, name) and 0 <= gap <= self.height * .02
                            and abs(first.x - second.x) <= self.width * .015):
                        right = max(first.x + first.width, second.x + second.width)
                        bottom = second.y + second.height
                        found.append(Box(min(first.x, second.x), first.y,
                                         right - min(first.x, second.x), bottom - first.y, name=name))
        return found

    def _supply_detail_cost(self, boxes):
        region = (.75, .84, .88, .91)
        cost = self._supply_number(boxes, region, cost=True)
        if cost is not None or self._supply_find(boxes, r'(?:消耗[-－—:：]?)?\d+', region, exact=True):
            return cost
        if len(self._supply_find(boxes, '消耗', region)) != 1:
            return None
        # Native 4K OCR sees 消耗 but misses its small 1. Re-read the same
        # frame; never override an ambiguous or invalid numeric reading.
        cropped = self.ocr(box=self.box_of_screen(*region), target_height=1080) or []
        return self._supply_number(cropped, region, cost=True)

    def _supply_preparation_cost(self, boxes):
        region = (.43, .55, .58, .64)
        row = self._supply_find(boxes, r'.+', region)
        # PP-OCRv6 can miss the small digit beside the ticket icon. Re-read
        # only a lone 消耗 label, never an invalid or conflicting amount.
        # Some event icons merge into the digit at 2x, so try native first.
        for scale in (1, 2):
            if len(row) != 1 or normalize_text(row[0].name) != '消耗':
                break
            row = enlarged_region(self, region, scale=scale)
        if len(self._supply_find(row, '消耗', region)) != 1 or len(self._supply_find(row, r'\d', region)) != 1:
            return None
        return self._supply_number(row, region, cost=True)

    def _supply_ticket_value(self, numbers, region):
        # LF-1-3: PP-OCRv6 reads the clipped ticket artwork as a separate
        # "2". On the 1918x1053 capture the icon ends at x=1810 and the
        # value starts at x=1839. Anchor the gap to the top-right HUD.
        scale = min(self.width / 1918, self.height / 1053)
        split = self.width - 106 * scale
        if len(numbers) == 1:
            if numbers[0].x + numbers[0].width <= split:
                return None  # An icon alone is never a ticket count.
            return self._supply_number(numbers, region)
        if len(numbers) != 2:
            return None
        icon, amount = sorted(numbers, key=lambda b: b.x)
        if icon.x + icon.width > split or amount.x < split:
            return None
        # Only the coloured artwork can be excluded. Two ordinary numbers
        # remain ambiguous even if a second OCR pass drops one of them.
        frame = getattr(self, 'frame', None)
        if (not isinstance(frame, np.ndarray) or frame.ndim != 3
                or frame.shape[:2] != (self.height, self.width)):
            return None
        patch = frame[round(icon.y):round(icon.y + icon.height),
                      round(icon.x):round(icon.x + icon.width), :3]
        if not patch.size or np.mean(np.ptp(patch, axis=2) > 35) < .05:
            return None
        digits = (split / self.width, *region[1:])
        value = self._supply_number([amount], digits)
        if value is not None and self._supply_number(enlarged_region(self, digits), digits) == value:
            return value
        return None

    def _supply_tickets(self, boxes):
        region = (0.93, 0.01, 0.99, 0.08)
        numbers = self._supply_find(boxes, r'\d+', region, exact=True)
        if not numbers:
            # Small ticket digits were missed by full-frame OCR on the actual
            # event/list captures. Re-read the same frame's header crop only.
            cropped = self.ocr(box=self.box_of_screen(*region), target_height=1080) or []
            numbers = self._supply_find(cropped, r'\d+', region, exact=True)
        if numbers:
            value = self._supply_ticket_value(numbers, region)
            if value is not None or len(numbers) > 1:
                return value
        # The 2026-10-02 native capture reads its ticket icon and 3 as "113";
        # an ordinary crop misses the digit altogether. Magnify the same
        # header, without trimming a digit from the original reading or
        # replacing multiple contradictory numeric controls.
        local = enlarged_region(self, region)
        numbers = self._supply_find(local, r'\d+', region, exact=True)
        if numbers:
            return self._supply_ticket_value(numbers, region)
        # The 1918x1007 capture's single zero is missed even at 2x. Read the
        # same header at 3x; never replace a conflicting numeric observation.
        local = enlarged_region(self, region, scale=3)
        return self._supply_ticket_value(self._supply_find(local, r'\d+', region, exact=True), region)

    def _supply_has_tickets(self, boxes):
        """Only distinguish positive, zero and unknown on a verified list."""
        # An icon on the left and an amount on the right can both look
        # numeric. For sweeps, positive readings need not agree on a count.
        region = (.93, .01, .99, .08)
        numbers = self._supply_find(boxes, r'\d+', region, exact=True)
        if numbers and all(re.fullmatch(r'0?[1-9]|[1-9]\d', normalize_text(b.name)) for b in numbers):
            split = self.width - 106 * min(self.width / 1918, self.height / 1053)
            if any(b.x >= split for b in numbers):
                return True
        value = self._supply_tickets(boxes)
        return None if value is None else value > 0

    def _supply_star_group(self, frame, box):
        if getattr(self, '_supply_skin', None) == 'synapse':
            return self._supply_synapse_stars(frame, box)
        template = _supply_template('cleared_star')
        if template is None or frame is None or frame.ndim != 3:
            return None
        frame, scale = _supply_graphics_view(frame)
        if frame is None:
            return None
        template = _supply_scaled_template(template, scale)
        view_height, view_width = frame.shape[:2]
        cx = (box.x + box.width / 2) / self.width * view_width
        cy = (box.y + box.height / 2) / self.height * view_height
        left, right = max(0, round(cx - 230 * scale)), min(view_width, round(cx + 22 * scale))
        top, bottom = max(0, round(cy - 25 * scale)), min(view_height, round(cy + 25 * scale))
        if right <= left or bottom <= top:
            return None
        hsv = cv2.cvtColor(frame[top:bottom, left:right], cv2.COLOR_BGR2HSV)
        mask = cv2.inRange(hsv, (0, 80, 70), (12, 255, 255)) | cv2.inRange(hsv, (165, 80, 70), (179, 255, 255))
        _, _, stats, centers = cv2.connectedComponentsWithStats(mask, 8)
        stars = []
        for (x, y, width, height, area), (sx, sy) in zip(stats[1:], centers[1:]):
            if not (round(12 * scale) <= width <= round(30 * scale)
                    and round(10 * scale) <= height <= round(25 * scale)
                    and 60 * scale ** 2 <= area <= 400 * scale ** 2):
                continue
            # Fit a component uniformly instead of stretching arbitrary
            # silhouettes to the reference star's width and height.
            fit_scale = min(template.shape[1] / width, template.shape[0] / height)
            size = max(1, round(width * fit_scale)), max(1, round(height * fit_scale))
            resized = cv2.resize(mask[y:y + height, x:x + width], size,
                                 interpolation=cv2.INTER_NEAREST)
            # Downsampling a binary reference creates fractional edge pixels.
            # Compare its majority mask and allow only integer-pixel alignment
            # rounding; never stretch either axis independently.
            expected = np.pad(template >= 128, 1)
            offset_x = 1 + (template.shape[1] - size[0]) // 2
            offset_y = 1 + (template.shape[0] - size[1]) // 2
            shifts = (-1, 0, 1) if scale < 1 else (0,)
            overlap = 0.
            for dy in shifts:
                for dx in shifts:
                    candidate = np.zeros_like(expected)
                    ox, oy = offset_x + dx, offset_y + dy
                    candidate[oy:oy + size[1], ox:ox + size[0]] = resized > 0
                    union = np.count_nonzero(candidate | expected)
                    overlap = max(overlap, np.count_nonzero(candidate & expected) / max(1, union))
            if overlap >= 0.70:
                stars.append((left + sx, top + sy))
        stars.sort()
        if (len(stars) == 3 and max(y for _, y in stars) - min(y for _, y in stars) <= round(4 * scale)
                and all(round(18 * scale) <= stars[i + 1][0] - stars[i][0] <= round(38 * scale)
                        for i in range(2))):
            return tuple(sum(point[axis] for point in stars) / 3 for axis in (0, 1))
        return None

    def _supply_synapse_stars(self, frame, box):
        template = _supply_template('synapse_cleared_stars')
        if (template is None or frame is None or frame.ndim != 3
                or not STAGE_RE.fullmatch(re.sub(r'\s+', '', box.name))):
            return None
        frame, scale = _supply_graphics_view(frame)
        if frame is None:
            return None
        template = _supply_scaled_template(template, scale)
        view_height, view_width = frame.shape[:2]
        cx = (box.x + box.width / 2) / self.width * view_width
        cy = (box.y + box.height / 2) / self.height * view_height
        left, right = max(0, round(cx - 230 * scale)), min(view_width, round(cx + 22 * scale))
        top, bottom = max(0, round(cy - 25 * scale)), min(view_height, round(cy + 25 * scale))
        crop = frame[top:bottom, left:right]
        if crop.shape[0] < template.shape[0] or crop.shape[1] < template.shape[1]:
            return None
        score = cv2.matchTemplate(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), template, cv2.TM_CCOEFF_NORMED)
        _, maximum, _, location = cv2.minMaxLoc(score)
        if maximum < .90:
            return None
        return (left + location[0] + template.shape[1] / 2,
                top + location[1] + template.shape[0] / 2)

    def _supply_selected(self, frame, box):
        if selected_pointer(frame, box):
            return True
        group = self._supply_star_group(frame, box)
        synapse = getattr(self, '_supply_skin', None) == 'synapse'
        template = _supply_template('synapse_selected_marker' if synapse else 'selected_marker')
        if (group is None and not synapse) or template is None:
            return False
        frame, scale = _supply_graphics_view(frame)
        if frame is None:
            return False
        template = _supply_scaled_template(template, scale)
        view_height, view_width = frame.shape[:2]
        if group is None:
            # A cleared card can have fewer than three stars; selection is
            # still the pointer plus gold border. The OCR right edge anchors
            # the same card even when the stars are merged into its label.
            group = ((box.x + box.width) / self.width * view_width - 172 * scale,
                     (box.y + box.height / 2) / self.height * view_height)
        x, y = group
        crop = frame[max(0, round(y - 135 * scale)):min(view_height, round(y - 60 * scale)),
                     max(0, round(x + 43 * scale)):min(view_width, round(x + 93 * scale))]
        if crop.shape[0] < template.shape[0] or crop.shape[1] < template.shape[1]:
            return False
        if synapse:
            gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
            if cv2.minMaxLoc(cv2.matchTemplate(gray, template, cv2.TM_CCOEFF_NORMED))[1] < .85:
                return False
            # Every cleared card has an orange check. Only the selected card
            # has both this white pointer and the gold top border.
            border = frame[max(0, round(y - 34 * scale)):min(view_height, round(y - 20 * scale)),
                           max(0, round(x - 85 * scale)):min(view_width, round(x + 170 * scale))]
            hsv = cv2.cvtColor(border, cv2.COLOR_BGR2HSV)
            mask = cv2.inRange(hsv, (8, 50, 100), (30, 255, 255))
            _, _, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
            pixel_rounding = 1 if scale < 1 else 0
            return any(width >= round(180 * scale)
                       and round(3 * scale) <= height <= round(10 * scale) + pixel_rounding
                       and area >= 600 * scale ** 2
                       for _, _, width, height, area in stats[1:])
        hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
        mask = cv2.inRange(hsv, (16, 75, 120), (40, 255, 255))
        return bool(cv2.minMaxLoc(cv2.matchTemplate(mask, template, cv2.TM_CCOEFF_NORMED))[1] >= 0.85)

    def _supply_stage_boxes(self, boxes):
        stages = self._supply_find(boxes, STAGE_RE, (0, 0.20, 0.90, 0.80))
        # Normalize the whole parsed identifier, never extract it from prose.
        stages = [box if box.name == normalize_text(box.name) else
                  Box(box.x, box.y, box.width, box.height, name=normalize_text(box.name),
                      confidence=box.confidence) for box in stages]
        if getattr(self, '_supply_skin', None) == 'synapse':
            # Full-frame OCR can join the three stars to a stage ID. Keep
            # exactly that observed decoration; do not search arbitrary text
            # for a stage substring. Completion needs the separate check glyph.
            decorated = self._supply_find(boxes, r'[*★☆米]{3}(?:[A-Z]{1,6}-\d+|1)-\d+',
                                          (0, .20, .90, .80), exact=True)
            for box in decorated:
                name = normalize_text(box.name)[3:]
                stages.append(Box(box.x, box.y, box.width, box.height, name=name))
        return stages

    def _supply_cleared(self, frame, box):
        return completed_check(frame, box, skin='auto') is not None

    def _supply_visible_stages(self, boxes, *, allow_single=False):
        stages = self._supply_stage_boxes(boxes)
        minimum = 1 if allow_single else 2
        bare = []
        prefixes = {}
        for box in stages:
            prefix = STAGE_RE.fullmatch(box.name)[1]
            if prefix is None:
                bare.append(box)
            else:
                prefixes[prefix] = prefixes.get(prefix, 0) + 1
        common = [prefix for prefix, count in prefixes.items() if count >= 2]
        if len(common) > 1 or (not common and len(prefixes) > 1):
            return []
        prefix = common[0] if common else next(iter(prefixes)) if len(prefixes) == 1 else None
        if prefix is None:
            return bare if len({box.name for box in bare}) >= minimum else []
        named = [box for box in stages if STAGE_RE.fullmatch(box.name)[1] == prefix]
        named_numbers = {self._supply_stage_order(box.name) for box in named}
        if len(prefixes) == 1:
            named += [box for box in bare if self._supply_stage_order(box.name) not in named_numbers]
        return named if len({box.name for box in named}) >= minimum else []

    @staticmethod
    def _supply_stage_order(name):
        return tuple(map(int, STAGE_RE.fullmatch(name).groups()[1:]))

    def _supply_unfinished_stage(self, boxes, frame):
        if getattr(self, '_supply_skin', None) != 'synapse':
            return None
        candidates = [box for box in self._supply_visible_stages(boxes)
                      if not self._supply_cleared(frame, box) and stage_label_enabled(frame, box)]
        candidates.sort(key=lambda box: self._supply_stage_order(box.name))
        if not candidates or sum(b.name == candidates[0].name for b in candidates) != 1:
            return None
        return candidates[0]

    def _supply_best_stage(self, boxes, frame):
        # At 4K each checkmark search is expensive. No earlier stage can
        # outrank the first cleared one in descending order.
        candidates = sorted(self._supply_stage_candidates(boxes),
                            key=lambda box: self._supply_stage_order(box.name), reverse=True)
        return next((box for box in candidates if self._supply_cleared(frame, box)), None)

    def _supply_stage_candidates(self, boxes):
        stages = self._supply_visible_stages(boxes, allow_single=True)
        cutoff = min((self._supply_stage_order(name)
                      for name in getattr(self, '_supply_rejected_stages', ())), default=None)
        return [stage for stage in stages
                if (cutoff is None or self._supply_stage_order(stage.name) < cutoff)
                and sum(other.name == stage.name for other in stages) == 1]

    def _supply_probe_stage(self, boxes):
        return max(self._supply_stage_candidates(boxes),
                   key=lambda stage: self._supply_stage_order(stage.name), default=None)

    def _supply_sidebar_present(self, boxes):
        return bool(self._supply_find(boxes, '挑战目标|作战目标|通关目标|敌方单位|作战奖励',
                                      (.74, .18, .99, .85))
                    or self._supply_find(boxes, '自律|挑战', (.74, .88, .995, .99)))

    def _supply_sweep_button(self, boxes, selected_name):
        buttons = self._supply_find(boxes, '自律', (.74, .88, .86, .98))
        if len(buttons) != 1 or re.search(
                r'未|不可|不能|无法|不支持', normalize_text(buttons[0].name)):
            return None
        explicit_stage = self._supply_find(boxes, STAGE_RE, (.74, .06, .99, .19), exact=True)
        if explicit_stage:
            if len(explicit_stage) != 1:
                return None
            shown = STAGE_RE.fullmatch(normalize_text(explicit_stage[0].name))
            requested = STAGE_RE.fullmatch(selected_name)
            if (requested is None or shown.groups()[1:] != requested.groups()[1:]
                    or (shown[1] and requested[1] and shown[1] != requested[1])):
                return None
        # This click only opens preparation. Verify the numeric cost there.
        return buttons[0]

    def _supply_failed(self, reason):
        self.info_set('活动自律', '未完成：' + reason)
        self.log_error('活动自律：' + reason)
        self.screenshot('activity_supply_failed')
        return False

    def _supply_event_name(self):
        return self.config.get('当前物资关卡名称', AUTO_EVENT_NAME)

    def _supply_entry_overlay(self, boxes):
        """Optional event help/close controls take precedence over the backdrop."""
        return bool(self._supply_find(
            boxes, '活动说明|活动介绍|活动规则|玩法说明|玩法介绍|玩法规则|玩法指引|活动指引',
            (.20, .08, .80, .80)) or self._supply_find(
                boxes, '关闭|知道了|我知道了', (.15, .08, .95, .95))
                    or self._supply_find(boxes, '确认|确定|取消', (.25, .18, .75, .82)))

    def _supply_recover_popup(self, boxes, deadline, *, entry=False):
        """Share one close budget across discovery, re-entry and the sweep."""
        attempts = getattr(self, '_supply_popup_attempts', 0)
        if attempts >= self.popup_recovery_limit or time.monotonic() >= deadline:
            return False
        if entry and not self.has_exit_popup(boxes):
            close = self._supply_find(boxes, '关闭|知道了|我知道了', (.15, .08, .95, .95))
            if len(close) == 1:
                self.sleep(.01)
                if time.monotonic() >= deadline:
                    return False
                self.log_info(f'活动物资：关闭活动入场说明，尝试{attempts + 1}/{self.popup_recovery_limit}')
                self.click(close[0], after_sleep=.5 if attempts == 0 else 1.)
                self._supply_popup_attempts = attempts + 1
                return True
        if not self.dismiss_popup_step(boxes, attempt=attempts,
                                       allow_blank=entry or self.has_recovery_popup(boxes)):
            return False
        self._supply_popup_attempts = attempts + 1
        return True

    def _supply_take_reentry(self, deadline):
        attempts = getattr(self, '_supply_reentries', 0)
        if attempts >= 2 or time.monotonic() >= deadline:
            return False
        self._supply_reentries = attempts + 1
        return True

    def _supply_menu_slots(self, boxes):
        """Read only status badges in the limited-event card row."""
        title = self._supply_find(boxes, '限时开启', (.025, .13, .33, .20))
        subtitle = self._supply_find(boxes, '定期参与活动可获得丰厚(?:报酬|奖励)',
                                     (.025, .20, .33, .24))
        if len(title) != 1 or len(subtitle) != 1:
            return None
        statuses = self._supply_find(boxes, '|'.join(EVENT_CARD_STATES), (.025, .54, .72, .62))
        slots = []
        for status in sorted(statuses, key=lambda box: box.x):
            text = normalize_text(status.name).strip('【】[]()!：:·')
            if text not in EVENT_CARD_STATES or (slots and status.x - slots[-1][1].x < self.width * .09):
                return None
            slots.append((text, status))
        return slots or None

    def _supply_menu_cards(self, boxes):
        """Read titles only when the user explicitly configured a keyword."""
        slots = self._supply_menu_slots(boxes)
        if slots is None:
            return None
        name_region = (.025, .82, .72, .895)
        names = [box for box in boxes
                 if name_region[0] <= (box.x + box.width / 2) / self.width <= name_region[2]
                 and name_region[1] <= (box.y + box.height / 2) / self.height <= name_region[3]
                 and (_supported_event_name(box.name) is not None or EVENT_TITLE_RE.fullmatch(normalize_text(box.name)))]
        if not names:
            return None
        cards = []
        used_names = set()
        for state, status in slots:
            # Recorded cards are about 0.124 screen-width wide. The status
            # starts at the upper-left inset and the title sits below it.
            matching = [(index, name) for index, name in enumerate(names)
                        if .015 <= (name.x + name.width / 2 - status.x) / self.width <= .105
                        and name.x >= status.x - self.width * .02
                        and name.x + name.width <= status.x + self.width * .125]
            if len(matching) != 1 or matching[0][0] in used_names:
                return None
            index, name = matching[0]
            used_names.add(index)
            cards.append((state, _supported_event_name(name.name) or normalize_text(name.name), status))
        if len(used_names) != len(names) or len({name for _, name, _ in cards}) != len(cards):
            return None
        return cards

    def _supply_menu_event(self, status):
        left, top = status.x / self.width, status.y / self.height
        frame = getattr(self, 'frame', None)
        if not isinstance(frame, np.ndarray) or frame.ndim != 3 or frame.shape[2] not in (3, 4):
            return _MenuEvent(left, None)
        height, width = frame.shape[:2]
        crop = frame[round((top + .07) * height):round((top + .22) * height),
                     round((left + .02) * width):round((left + .09) * width), :3]
        if not crop.size or float(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY).std()) < 8:
            return _MenuEvent(left, None)
        return _MenuEvent(left, cv2.resize(crop, (12, 16), interpolation=cv2.INTER_AREA).tobytes())

    def _supply_open_current_event(self, deadline):
        """Open a verified active card; check its layout only after entering."""
        keyword = self.config.get('活动名称关键词', '')
        if not isinstance(keyword, str):
            return self._supply_failed('活动名称关键词必须是文字，请修改活动物资设置')
        keyword = normalize_text(keyword)
        resume_event = getattr(self, '_supply_resume_event', None)
        legacy_resume = resume_event if isinstance(resume_event, str) else None
        previous = None
        stable = 0
        entered_menu = False
        menu_frames = 33
        for index in range(menu_frames):
            if time.monotonic() >= deadline:
                break
            if index:
                self.next_frame()
            boxes = self.ocr() or []
            if time.monotonic() >= deadline:
                break
            if self.has_recovery_popup(boxes) or any(self.popup_close_pattern.search(
                    re.sub(r'\s+', '', box.name or '')) for box in boxes):
                previous, stable = None, 0
                if not self._supply_recover_popup(boxes, deadline):
                    return self._supply_failed('限时开启弹窗恢复次数已用尽')
                continue
            entries = self._supply_find(boxes, '限时开启', (.82, .18, .98, .32))
            if len(entries) == 1 and self.is_main():
                if entered_menu and not self._supply_take_reentry(deadline):
                    return self._supply_failed('限时开启菜单重入次数已用尽')
                if time.monotonic() >= deadline:
                    break
                self.click(entries[0], after_sleep=.5)
                entered_menu = True
                previous, stable = None, 0
                continue
            if keyword or legacy_resume:
                cards = self._supply_menu_cards(boxes)
            else:
                slots = self._supply_menu_slots(boxes)
                cards = [(state, '', status) for state, status in slots] if slots else None
            if index == 0 and cards is None:
                return self._supply_failed('未唯一识别主页限时开启入口')
            signature = tuple((state, name, round(status.x / self.width, 2))
                              for state, name, status in cards) if cards else None
            stable = stable + 1 if signature is not None and signature == previous else 1
            previous = signature
            if signature is not None and stable >= 2:
                opened = [(name, target) for status, name, target in cards if status == '开启中']
                if not opened and index + 1 < menu_frames:
                    self.sleep(.3)
                    continue
                self.info_set('发现开放活动', f'{len(opened)}张开启中卡片' if opened else '无')
                if keyword:
                    self.info_set('活动名称关键词', keyword)
                candidates = [(status, self._supply_menu_event(status))
                              for name, status in opened if (not keyword or keyword in name)
                              and (not legacy_resume or name == legacy_resume)]
                if isinstance(resume_event, _MenuEvent):
                    candidates = [(status, card) for status, card in candidates
                                  if resume_event.matches(card)]
                if not candidates:
                    reason = ('恢复后未核实原活动卡片，不进入其他活动' if resume_event else
                              '未找到开启中且名称包含关键词的活动：' + keyword if keyword else
                              '限时开启菜单未发现开启中的物资活动')
                    return self._supply_failed(reason)
                status, card = candidates[0]
                target = Box(round(status.x + .05 * self.width), round(status.y + .14 * self.height),
                             1, 1, name=OPEN_EVENT_CARD)
                self.screenshot('activity_supply_menu_verified')
                if time.monotonic() >= deadline:
                    break
                self.click(target, after_sleep=.5)
                return resume_event or card
            self.sleep(.3)
        return self._supply_failed('未稳定识别限时开启菜单的活动卡片与开放状态')

    def _supply_open_event(self, deadline):
        """Retain the legacy DailyTask's explicitly configured banner route."""
        expected = str(self._supply_event_name()).strip()
        home_boxes = self.ocr() or []
        banners = self._supply_banner(home_boxes)
        if not banners:
            home_boxes = self.ocr(box=self.box_of_screen(.025, .10, .18, .30), target_height=1080) or []
            banners = self._supply_banner(home_boxes)
        if len(banners) != 1 or time.monotonic() >= deadline:
            return self._supply_failed('未唯一识别已验证的主页活动入口')
        event_name = _supported_event_name(banners[0].name)
        if event_name is None:
            return self._supply_failed('活动入口未对应唯一已适配活动')
        allowed_names = ('', AUTO_EVENT_NAME, event_name)
        if event_name == SYNAPSE_NAME:
            allowed_names += ('静默突触·初篇',)
        if re.sub(r'\s+', '', expected) not in allowed_names:
            return self._supply_failed('主页活动名称与配置不符：' + event_name)
        self.click(banners[0], after_sleep=0.5)
        return event_name

    def _supply_result_blocked(self, boxes):
        return bool(self._supply_find(boxes, '自律准备|确认|确定|取消', (.25, .18, .75, .82))
                    or self._supply_find(
                        boxes, '循环进行中|作战开始|战斗开始|行动结束|行动完成|战斗中|任务完成|任务失败|对战胜利|对战失败',
                        (0, 0, 1, 1)))

    def _supply_reward_controls(self, boxes, submitted):
        title = r'获得(?:道具|奖励)'
        reward = self._supply_find(boxes, title, (.3, .04, .7, .25))
        close = self._supply_find(boxes, self.popup_close_pattern, (.25, .80, .75, .98))
        if submitted and not reward and len(close) == 1:
            reward = self._supply_find(enlarged_region(self, (.42, .055, .58, .17)), title)
        elif submitted and len(reward) == 1 and not close:
            close = self._supply_find(enlarged_region(self, (.40, .835, .60, .957)), self.popup_close_pattern)
        return reward, close

    def _supply_known_page(self, boxes, event_name, selected_name, *, after_reward=False, sweep_detail=False):
        """Recognize a page reached after ESC without treating it as success."""
        mode = self._supply_find(boxes, '物资模式', (.4, .04, .6, .11))
        modal = (('自律准备', (.35, .19, .65, .29)),
                 ('自律作战次数', (.35, .33, .65, .40)),
                 ('确认', (.50, .68, .72, .79)), ('取消', (.28, .68, .48, .79)))
        # The observed preparation overlay hides the chapter title. It can
        # only restore a previously selected stage. The maximum still needs
        # two fresh checks before any confirmation.
        if (selected_name and len(mode) == 1
                and all(len(self._supply_find(boxes, text, region)) == 1 for text, region in modal)):
            return 'modal'
        if after_reward and self._supply_result_blocked(boxes):
            return None
        if isinstance(event_name, _MenuEvent):
            layout = self._supply_overview_layout(boxes)
            skin = getattr(self, '_supply_skin', None)
            if layout and (skin is None or layout == ('synapse_event' if skin == 'synapse' else 'event')):
                return layout
            if skin == 'synapse':
                if len(self._supply_chapter_header(boxes)) != 1:
                    return None
                if len(self._supply_find(boxes, '剧情模式', (.4, .04, .6, .11))) == 1:
                    return 'chapter'
        elif event_name == SYNAPSE_NAME:
            overview = (
                (SYNAPSE_NAME, (.40, .83, .60, .94)),
                (r'活动时间.*\d{4}.*', (.65, .01, .93, .07)),
                ('突触网络', (.03, .15, .17, .24)),
            )
            if all(len(self._supply_find(boxes, pattern, region)) == 1 for pattern, region in overview):
                return 'synapse_event'
            if len(self._supply_chapter_header(boxes)) != 1:
                return None
            if len(self._supply_find(boxes, '剧情模式', (.4, .04, .6, .11))) == 1:
                return 'chapter'
        elif self._supply_overview_name(boxes) == event_name:
            return 'event'
        if len(mode) != 1:
            return None
        if self._supply_find(boxes, '自律准备|确认|确定|取消', (.25, .18, .75, .82)):
            return None
        if after_reward:
            expected_stage = STAGE_RE.fullmatch(selected_name or '')
            observed_prefixes = {STAGE_RE.fullmatch(box.name)[1] for box in self._supply_stage_boxes(boxes)} - {None}
            if (expected_stage and expected_stage[1] and observed_prefixes
                    and expected_stage[1] not in observed_prefixes):
                return None  # An explicitly different stage family is not our settlement.
        if self._supply_sidebar_present(boxes):
            if (after_reward
                    and len(self._supply_find(boxes, '自律', (.74, .88, .86, .98))) == 1
                    and len(self._supply_find(boxes, '挑战目标', (.74, .18, .99, .35))) == 1):
                # Closing this verified chapter's sidebar is not a new sweep.
                # Its selected-stage pointer/label may disappear at settlement.
                return 'detail'
            if sweep_detail and not after_reward:
                return 'detail'
            stage = self._supply_find(self._supply_stage_boxes(boxes), re.escape(selected_name or ''), exact=True)
            if (len(stage) == 1 and self._supply_selected(self.frame, stage[0])
                    and len(self._supply_find(boxes, '自律', (.74, .88, .86, .98))) == 1
                    and len(self._supply_find(boxes, '挑战目标', (.75, .20, .89, .30))) == 1):
                return 'detail'
            return None
        if self._supply_visible_stages(boxes, allow_single=not after_reward):
            return 'list'
        return None

    def collect_current_activity_supplies(self):
        self._supply_sweep_submitted = False
        if (getattr(self, '_supply_battle_phase', 'idle') in ('submitted', 'active', 'result')
                and self.recover_pending_supply_battle() is not True):
            return self._supply_failed('上次自动挑战尚未确认返回物资列表，保留现场，不重复挑战或返航')
        self.info_set('current_task', 'activity_supplies')
        self._supply_popup_attempts = 0
        self._supply_reentries = 0
        self._supply_resume_event = None
        self._supply_chapter_name = None
        self._supply_rejected_stages = set()
        self.ensure_main()
        self.next_frame()
        if not self.is_main():
            return self._supply_failed('未确认主页，未点击主活动入口')
        deadline = time.monotonic() + self.supply_timeout
        self._supply_skin = None
        event_name = self._supply_open_event(deadline)
        if not event_name:
            return False
        menu_route = isinstance(event_name, _MenuEvent)
        self._supply_skin = None if menu_route else 'synapse' if event_name == SYNAPSE_NAME else 'legacy'
        state = 'overview' if menu_route else 'synapse_event' if self._supply_skin == 'synapse' else 'event'
        selected_name = None
        sweep_requested = False
        numeric_target = None
        using_slider = False
        verified = closes = zero_verified = 0
        reward_closed = False
        reward_deadline = None
        submission_progressed = False
        submitted = recovering = False
        battle_selected = False
        list_balance = None
        battle_list_signature = None
        battle_list_frames = 0
        action_attempts = {}
        read_attempts = {}
        result_observations = set()
        entry_unknown_since = None
        entry_probe_after_two = False

        def retry_read(key, reason):
            attempts = read_attempts.get(key, 0) + 1
            read_attempts[key] = attempts
            self.log_info(f'活动物资：{reason}，重新取帧核对{attempts}/4')
            if attempts >= 4:
                return False
            self.sleep(1.0 if attempts == 1 else 1.5)
            return True

        def click_step(action, target_box, *, confirm=False, back=False):
            attempts = action_attempts.get(action, 0)
            if attempts >= 4:
                return False
            self.sleep(.01)
            if time.monotonic() >= deadline:
                return False
            action_attempts[action] = attempts + 1
            self.log_info(f'活动物资：{action}，尝试{attempts + 1}/4')
            delay = (1.0 if attempts == 0 else 1.5) if confirm else (.5 if attempts == 0 else 1.0)
            if confirm:
                # A failed input call can still deliver the click. Only this
                # flow can retry it against the same verified preparation.
                self._supply_sweep_submitted = True
            if back:
                self.back(after_sleep=delay)
            elif isinstance(target_box, tuple):
                self.click(*target_box, after_sleep=delay)
            else:
                self.click(target_box, after_sleep=delay)
            return True

        for _ in range(self.supply_max_frames):
            if time.monotonic() >= deadline:
                break
            self.next_frame()
            boxes = self.ocr() or []
            if time.monotonic() >= deadline:
                break
            if not reward_closed and reward_deadline is not None and time.monotonic() >= reward_deadline:
                return self._supply_failed('自律确认后未识别到结算反馈，未重新提交')
            entry_phase = not submitted and state in ('overview', 'event', 'synapse_event', 'chapter')
            entry_overlay = entry_phase and self._supply_entry_overlay(boxes)
            if self.has_recovery_popup(boxes) or entry_overlay:
                verified = zero_verified = 0
                battle_list_signature, battle_list_frames = None, 0
                if not self._supply_recover_popup(boxes, deadline, entry=entry_overlay):
                    return self._supply_failed('活动物资弹窗恢复次数已用尽')
                entry_unknown_since = None
                recovering = True
                continue
            reward, close = self._supply_reward_controls(boxes, submitted)
            if reward or close:
                zero_verified = 0
                verified = 0
                if submitted:
                    submission_progressed = True
                    if self._supply_result_blocked(boxes):
                        if not retry_read('reward_overlay', '结算页面仍有确认弹窗或战斗标记'):
                            return self._supply_failed('结算受阻，未操作背景')
                        continue
                # The 3838x2133 result can lose its title. Only the centered
                # result close after a verified ALL submission can switch us
                # to read-only settlement. Completion still needs two clean
                # observations of zero tickets in the original event.
                partial = (submitted and not reward and (using_slider or numeric_target is not None)
                           and bool(self._supply_find(close, '点击空白处关闭|点击空白关闭',
                                                      (.46, .85, .54, .94), exact=True)))
                if submitted and len(close) == 1 and (len(reward) == 1 or partial):
                    if closes >= 3:
                        return self._supply_failed('自律奖励弹窗关闭3次仍未消失')
                    if closes == 0:
                        if partial:
                            self.log_info('活动物资：奖励标题未读清，关闭后核对活动票是否用尽')
                            self.screenshot('activity_supply_reward_title_missing')
                        else:
                            self.screenshot('activity_supply_rewards')
                    if time.monotonic() >= deadline:
                        break
                    self.click(close[0], after_sleep=0.4)
                    closes += 1
                    reward_closed = True
                    state = 'result'
                elif not reward and close:
                    if not self._supply_recover_popup(boxes, deadline):
                        return self._supply_failed('活动物资弹窗恢复次数已用尽')
                    recovering = True
                self.sleep(0.3)
                continue
            if self._supply_skin == 'synapse':
                boxes = self._supply_read_chapter_header(boxes)
            if state not in ('overview', 'event', 'synapse_event') or self._supply_stage_boxes(boxes):
                boxes = self._supply_read_mode_header(boxes)
            mode = self._supply_find(boxes, r'物资模式', (0.4, 0.04, 0.6, 0.11))
            chapter_ok = self._supply_skin != 'synapse' or len(self._supply_chapter_header(boxes)) == 1
            forbidden = self._supply_find(boxes, r'.*(?:购买|补充|充值|次数不足|资源不足|票券不足|坍塌晶条|体力不足).*',
                                           (0.2, 0.2, 0.8, 0.82))
            if forbidden:
                cancel = self._supply_find(boxes, r'取消', (0.25, 0.60, 0.5, 0.82))
                if len(cancel) == 1:
                    self.click(cancel[0], after_sleep=0.3)
                return self._supply_failed('出现购买、补充或资源不足提示，未补票')
            if state == 'close_detail':
                if len(mode) != 1 or not chapter_ok or self._supply_result_blocked(boxes):
                    self.sleep(.3)
                    continue
                if self._supply_sidebar_present(boxes):
                    if not click_step('返回选关列表', None, back=True):
                        return self._supply_failed('选关侧栏关闭4次仍未返回列表')
                elif self._supply_visible_stages(boxes, allow_single=True):
                    state = 'list'
                    selected_name = None
                    sweep_requested = False
                    read_attempts['detail_sweep'] = 0
                    action_attempts['选择物资关卡'] = 0
                    action_attempts['打开自律准备'] = 0
                    action_attempts['返回选关列表'] = 0
                self.sleep(.3)
                continue
            if state == 'event' and not submitted and not menu_route:
                overview_name = self._supply_overview_name(boxes)
                if overview_name is not None and overview_name != event_name:
                    return self._supply_failed('活动页面名称与所选入口不符')
                page = 'event' if overview_name else None
            else:
                page = self._supply_known_page(boxes, event_name, selected_name,
                                               after_reward=submitted and reward_closed,
                                               sweep_detail=bool(selected_name and not battle_selected and not submitted))
            if not submitted and page == 'modal' and not sweep_requested:
                return self._supply_failed('未请求自律却出现准备弹窗，不操作')
            if menu_route and state == 'overview' and page not in ('event', 'synapse_event'):
                page = None
            if menu_route and page in ('event', 'synapse_event') and self._supply_skin is None:
                self._supply_skin = 'synapse' if page == 'synapse_event' else 'legacy'
            if time.monotonic() >= deadline:
                break
            if entry_phase and not recovering and page is None:
                # First-visit popups may only have a graphical X. Give loading
                # frames time to settle, then try the normal blank/ESC close
                # budget. A recognized clean event page never enters this path.
                now = time.monotonic()
                if entry_unknown_since is None:
                    entry_unknown_since = now
                if now - entry_unknown_since < 3.:
                    self.sleep(.5)
                    continue
                self.screenshot('activity_supply_entry_blocked')
                self.log_info('活动物资：入场页面尚未识别，尝试关闭可能的首次活动弹窗')
                if not self._supply_recover_popup(boxes, deadline, entry=True):
                    return self._supply_failed('活动入场弹窗恢复次数已用尽')
                entry_unknown_since = None
                recovering = True
                continue
            if page is not None:
                entry_unknown_since = None
            if submitted and reward_closed and page != 'modal' and self._supply_result_blocked(boxes):
                verified = zero_verified = 0
                if 'blocked' not in result_observations:
                    result_observations.add('blocked')
                    self.log_info('活动物资：领奖后有确认弹窗或战斗标记，等待干净页面，不操作背景')
                    self.screenshot('activity_supply_result_blocked')
                self.sleep(.3)
                continue
            if submitted and page is not None and page != 'modal':
                # Once this modal has actually advanced, never submit again,
                # even if recovery later opens an identical preparation page.
                submission_progressed = True
            home = False
            menu = None
            if recovering or (submitted and reward_closed):
                home_entry = self._supply_find(boxes, '限时开启', (.82, .18, .98, .32))
                menu = self._supply_menu_slots(boxes)
                home_anchor = len(home_entry) == 1 or (not menu_route and len(self._supply_banner(boxes)) == 1)
                home = page is None and home_anchor and self.is_main(esc=False)
                if submitted and reward_closed:
                    observed = 'home' if home else 'menu' if menu is not None else page or 'unknown'
                    if observed not in result_observations:
                        result_observations.add(observed)
                        self.log_info(f'活动物资：领奖后页面={observed}，仅收尾和核验票数，不再提交自律')
                        self.screenshot('activity_supply_result_' + observed)
                    if home or menu is not None:
                        recovering = True
            if recovering:
                if menu is not None or home:
                    submission_progressed = submission_progressed or submitted
                    if not self._supply_take_reentry(deadline):
                        return self._supply_failed('活动物资页面重入次数已用尽')
                    self._supply_resume_event = event_name
                    reopened = (self._supply_open_current_event(deadline) if menu is not None
                                else self._supply_open_event(deadline))
                    if reopened != event_name:
                        return self._supply_failed('恢复后未重新进入原活动')
                    state = 'overview' if menu_route else 'synapse_event' if self._supply_skin == 'synapse' else 'event'
                    if not submitted:
                        selected_name = None
                        sweep_requested = False
                    recovering = False
                    verified = zero_verified = 0
                    continue
                if page is not None:
                    if submitted and page == 'modal' and submission_progressed:
                        return self._supply_failed('自律页面已推进，恢复后不重复提交')
                    resumed = ('confirm_pending' if submitted and page == 'modal' else
                               'result' if submitted and page in ('detail', 'list') else
                               'verify' if page == 'modal' and state == 'verify' else page)
                    if resumed != state and not self._supply_take_reentry(deadline):
                        return self._supply_failed('活动物资页面重入次数已用尽')
                    state = resumed
                    recovering = False
                    verified = zero_verified = 0
                else:
                    if not self._supply_recover_popup(boxes, deadline, entry=entry_phase):
                        return self._supply_failed('未恢复到已识别的活动物资页面')
                    continue
            elif page is not None:
                if submitted:
                    if page == 'modal':
                        if submission_progressed:
                            return self._supply_failed('已观察到自律推进，不重复确认准备页')
                        state = 'confirm_pending'
                    elif page in ('detail', 'list'):
                        state = 'result'
                    elif reward_closed and page != state:
                        if (state not in ('overview', 'synapse_event', 'event', 'chapter')
                                and not self._supply_take_reentry(deadline)):
                            return self._supply_failed('领奖后返回物资页面次数已用尽')
                        state = page
                        zero_verified = 0
                else:
                    # A sent click may be dropped or arrive during an animation.
                    # Retry from the page we can still see, with shared limits.
                    state = 'verify' if page == 'modal' and state == 'verify' else page
            if submitted and state == 'list' and len(mode) == 1:
                state = 'result'
            if state == 'synapse_event':
                if page == 'synapse_event':
                    chapter = self._supply_synapse_entry(boxes)
                    if chapter is None:
                        return self._supply_failed('当前活动未找到已开放的物资章节')
                    self._supply_chapter_name = _chapter_title(chapter.name)
                    self.info_set('当前主活动', self._supply_chapter_name)
                    if not click_step('进入活动章节', chapter):
                        return self._supply_failed('活动章节点击4次仍未推进')
                    state = 'chapter'
            elif state == 'chapter':
                chapter = self._supply_chapter_header(boxes)
                story = self._supply_find(boxes, '剧情模式', (.4, .04, .6, .11))
                if len(chapter) == len(mode) == 1:
                    state = 'list'
                elif len(chapter) == len(story) == 1:
                    supplies = self._supply_chapter_mode_entry(boxes)
                    if supplies is not None and time.monotonic() < deadline:
                        if supplies.name == '物资（剧情相邻页签）':
                            self.log_info('活动物资：物资文字不可读，按剧情页签右侧相邻位置尝试切换')
                        if not click_step('打开物资模式', supplies):
                            return self._supply_failed('物资模式点击4次仍未推进')
                        # A sent click does not establish a mode change. The
                        # next frame's header/page recognition advances us.
            elif state == 'event':
                if page == 'event':
                    supplies = (select_supply_entry(
                        boxes, self.width, self.height,
                        candidates=self._supply_find(boxes, '物资模式', (.02, .73, .99, .99)))
                        if menu_route else self._supply_mode_entry(boxes))
                    if supplies is None:
                        return self._supply_failed('当前活动未找到已开放的物资入口')
                    self.info_set('当前主活动', '已验证开放活动总览' if menu_route else event_name)
                    attempts = action_attempts.get('打开物资模式', 0)
                    # An X-only overlay can leave all background labels
                    # readable. After two dropped entry clicks, try one blank
                    # close and retry. If the third still fails, finish the
                    # shared blank/ESC ladder before the final entry attempt.
                    # A normal first click never invokes these extra inputs.
                    probe = (menu_route or event_name == HEATDEATH_NAME) and (
                        (attempts == 2 and not entry_probe_after_two)
                        or (attempts == 3 and self._supply_popup_attempts <= self.popup_blank_rounds))
                    if probe:
                        entry_probe_after_two = True
                        self.log_info('活动物资：入口点击未推进，尝试关闭可能遮挡的首次活动弹窗')
                        self.screenshot('activity_supply_entry_stalled')
                        if not self._supply_recover_popup(boxes, deadline, entry=True):
                            return self._supply_failed('活动入口受阻且弹窗恢复次数已用尽')
                        recovering = True
                        continue
                    if not click_step('打开物资模式', supplies):
                        return self._supply_failed('物资模式点击4次仍未推进')
                    state = 'list'
            elif state == 'list':
                if len(mode) != 1:
                    if not retry_read('list_mode', '选关页物资模式标题未读清'):
                        return self._supply_failed('物资模式标题连续4次无法核实，未选择关卡')
                    continue
                read_attempts['list_mode'] = 0
                if not chapter_ok:
                    zero_verified = 0
                    continue
                if self._supply_result_blocked(boxes):
                    zero_verified = 0
                    continue
                if self._supply_sidebar_present(boxes):
                    zero_verified = 0
                    state = 'close_detail'
                    continue
                if page != 'list':
                    zero_verified = 0
                    self.sleep(.3)
                    continue
                has_tickets = self._supply_has_tickets(boxes)
                if time.monotonic() >= deadline:
                    break
                if has_tickets is None:
                    zero_verified = 0
                    battle_list_signature, battle_list_frames = None, 0
                    if not retry_read('list_tickets', '列表活动票数未读清'):
                        return self._supply_failed('列表活动票数连续4次无法核实，未选择自律关卡')
                    continue
                read_attempts['list_tickets'] = 0
                if not has_tickets:
                    # Zero tickets do not require any stage to be cleared.
                    # A new/partly played chapter is still a valid list page.
                    zero_verified = zero_verified + 1 if self._supply_visible_stages(boxes) else 0
                    if zero_verified >= 2:
                        self.screenshot('activity_supply_already_zero')
                        self.ensure_main()
                        self.info_set('活动自律', '当前活动票为0，无需自律')
                        return True
                    self.sleep(0.3)
                    continue
                zero_verified = 0
                battle_selected = False
                chosen = (None if self._supply_rejected_stages else self._supply_best_stage(boxes, self.frame))
                if chosen is None:
                    if not self._supply_rejected_stages and self.config.get('未通关关卡自动挑战', False):
                        chosen = self._supply_unfinished_stage(boxes, self.frame)
                        battle_selected = chosen is not None
                    if chosen is None:
                        chosen = self._supply_probe_stage(boxes)
                    if chosen is None:
                        if not retry_read('cleared_stage', '未识别到可自律的已通关关卡'):
                            return self._supply_failed('未找到可自律的物资关卡')
                        continue
                if chosen is not None:
                    if battle_selected:
                        # Optional first clears spend one ticket per battle
                        # and still require exact before/after balances.
                        list_balance = self._supply_tickets(boxes)
                        if list_balance is None or list_balance <= 0:
                            battle_list_signature, battle_list_frames = None, 0
                            if not retry_read('battle_tickets', '首次挑战前未确认票数'):
                                return self._supply_failed('首次挑战前未确认票数，未开始战斗')
                            continue
                        signature = (chosen.name, list_balance)
                        battle_list_frames = battle_list_frames + 1 if signature == battle_list_signature else 1
                        battle_list_signature = signature
                        if battle_list_frames < 2:
                            self.sleep(.5)
                            continue
                    selected_name = chosen.name
                    self.info_set('活动物资关卡', selected_name)
                    if not click_step('选择物资关卡', chosen):
                        self._supply_rejected_stages.add(selected_name)
                        selected_name = None
                        action_attempts['选择物资关卡'] = 0
                        continue
                    sweep_requested = False
                    read_attempts['detail_sweep'] = 0
                    state = 'detail'
            elif state == 'detail' and len(mode) == 1:
                if self._supply_result_blocked(boxes):
                    self.sleep(.3)
                    continue
                if not chapter_ok:
                    self.sleep(.3)
                    continue
                if battle_selected and selected_name:
                    stage = self._supply_find(self._supply_stage_boxes(boxes), re.escape(selected_name), exact=True)
                    goals = self._supply_find(boxes, '挑战目标', (.75, .20, .89, .30))
                    cost = self._supply_detail_cost(boxes)
                    challenge = self._supply_find(boxes, '挑战', (.86, .88, .995, .99))
                    if time.monotonic() >= deadline:
                        break
                    if (len(challenge) == len(stage) == len(goals) == 1
                            and cost == 1 and self._supply_selected(self.frame, stage[0])):
                        started_at = time.monotonic()
                        result = self._supply_run_optional_battle(challenge[0], list_balance, selected_name)
                        # Combat has its own bounded budget. It must return to
                        # a verified supply list before this flow can resume.
                        deadline += time.monotonic() - started_at
                        if not result.success or not result.returned_to_list:
                            return self._supply_failed('自动挑战：' + result.reason)
                        state = 'list'
                        selected_name = None
                        battle_selected = False
                        action_attempts.clear()
                        read_attempts.clear()
                        continue
                elif not selected_name and self._supply_sidebar_present(boxes):
                    state = 'close_detail'
                elif page == 'detail' and selected_name:
                    sweep = self._supply_sweep_button(boxes, selected_name)
                    if time.monotonic() >= deadline:
                        break
                    if sweep is None:
                        if not retry_read('detail_sweep', '侧栏未识别到可尝试的自律按钮'):
                            self._supply_rejected_stages.add(selected_name)
                            state = 'close_detail'
                        continue
                    read_attempts['detail_sweep'] = 0
                    if not click_step('打开自律准备', sweep):
                        self.log_info('活动物资：当前关卡未打开自律准备，回列表尝试上一关')
                        self._supply_rejected_stages.add(selected_name)
                        state = 'close_detail'
                        continue
                    sweep_requested = True
                    state = 'modal'
            elif state in ('modal', 'verify', 'confirm_pending') and len(mode) == 1:
                title = self._supply_find(boxes, r'自律准备', (0.35, 0.19, 0.65, 0.29))
                label = self._supply_find(boxes, r'自律作战次数', (0.35, 0.33, 0.65, 0.40))
                confirm = self._supply_find(boxes, r'确认', (0.50, 0.68, 0.72, 0.79))
                cancel = self._supply_find(boxes, r'取消', (0.28, 0.68, 0.48, 0.79))
                if not (len(title) == len(label) == len(confirm) == len(cancel) == 1):
                    verified = 0
                    self.sleep(0.3)
                    continue
                # A positive list balance is enough. The ticket artwork,
                # quantity and cost can all be unreadable in this dialog.
                controls = sweep_controls(self.frame, with_position=True)
                if state == 'modal':
                    using_slider = controls is not None
                    numeric_target = None
                if using_slider:
                    # A late copy of the dialog cannot authorize a second
                    # submission without a known, unchanged numeric balance.
                    if submitted:
                        self.sleep(.3)
                        continue
                    if controls is None:
                        verified = 0
                        if not retry_read('slider', '未识别到自律滑条与最大按钮'):
                            return self._supply_failed('未能确认已选最大次数，未提交')
                        continue
                    read_attempts['slider'] = 0
                    position, all_button = controls
                    at_maximum = position == 'max'
                else:
                    # Compatibility for layouts without the recognized slider.
                    count = self._supply_number(boxes, (.45, .39, .55, .455))
                    cost = self._supply_preparation_cost(boxes)
                    balance = self._supply_tickets(boxes)
                    if time.monotonic() >= deadline:
                        break
                    if state == 'modal':
                        if not (balance and count and count <= balance and cost == count):
                            if not retry_read('preparation_values', '未识别滑条，备用次数核对未通过'):
                                return self._supply_failed('无法核实自律准备页最大次数，未确认')
                            continue
                        read_attempts['preparation_values'] = 0
                        numeric_target = balance
                    elif balance is not None and balance != numeric_target:
                        return self._supply_failed('活动票余额已变化，不重复提交自律')
                    if not (balance == numeric_target and count and cost == count and count <= balance):
                        verified = 0
                        self.sleep(.3)
                        continue
                    all_button = (.65, .517)
                    at_maximum = count == numeric_target
                if state == 'modal' or not at_maximum:
                    verified = 0
                    if not submitted and not click_step('选择最大次数', all_button):
                        return self._supply_failed('最大次数点击4次仍未生效')
                    if not submitted:
                        state = 'verify'
                else:
                    verified += 1
                    if verified >= 2:
                        quantity = '最大' if using_slider else numeric_target
                        self.info_set('活动自律次数', quantity)
                        if not submitted:
                            self.screenshot('activity_supply_max_verified')
                        if time.monotonic() >= deadline:
                            break
                        self.log_info(f'活动自律：关卡={selected_name}，自律次数={quantity}')
                        submitted = True
                        if not click_step('确认自律次数', confirm[0], confirm=True):
                            return self._supply_failed('自律确认4次仍未推进')
                        reward_deadline = time.monotonic() + 12
                        state = 'confirm_pending'
                        verified = 0
            elif state == 'result' and reward_closed:
                if page == 'detail':
                    zero_verified = 0
                    if not click_step('关闭结算侧栏', None, back=True):
                        return self._supply_failed('结算侧栏关闭4次仍未返回列表')
                    self.sleep(0.3)
                    continue
                if page != 'list':
                    zero_verified = 0
                    if not retry_read('result_page', '结算后未识别到原活动物资列表'):
                        return self._supply_failed('未能核验原活动物资列表，未重新提交')
                    continue
                read_attempts['result_page'] = 0
                has_tickets = self._supply_has_tickets(boxes)
                if time.monotonic() >= deadline:
                    break
                if has_tickets is not False:
                    zero_verified = 0
                    reason = '领奖后列表票数未读清' if has_tickets is None else '领奖后列表仍有活动票'
                    if not retry_read('result_tickets', reason):
                        return self._supply_failed(reason + '，未再次自律')
                    continue
                read_attempts['result_tickets'] = 0
                zero_verified += 1
                if zero_verified >= 2:
                    self.screenshot('activity_supply_zero_tickets')
                    self.ensure_main()
                    self.info_set('活动自律', '已使用现有活动票并确认余额0')
                    return True
            else:
                zero_verified = 0
                verified = 0
            self.sleep(0.3)
        return self._supply_failed('流程未确认完成，阶段=' + state)
