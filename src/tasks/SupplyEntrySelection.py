"""Select the newest open supply entry from one fresh OCR observation.

The caller confirms the event page and may supply its verified chapter/button
boxes. This module only ranks that page's entries; it never clicks or checks
the real-world date. Dates outrank proximity to 挑战模式·下篇, then position.
"""

from dataclasses import dataclass
from datetime import date
import re
import unicodedata

from ok import Box
from src.tasks.FixedText import fixed_text_matches


_DATE_RANGE = re.compile(
    r'(?<![\d.])(?:(?P<sy>20\d{2})[./])?(?P<sm>\d{1,2})[./](?P<sd>\d{1,2})'
    r'(?:/\d{1,2}:\d{2})?[-—–~至]'
    r'(?:(?P<ey>20\d{2})[./])?(?P<em>\d{1,2})[./](?P<ed>\d{1,2})'
    r'(?:/\d{1,2}:\d{2})?(?![\d.])'
)
_CLOSED = re.compile(r'未(?:开启|开放|开|解锁)|尚未开放|暂未开放')
_NOT_ENTRY = re.compile(r'[%％]|进度|说明|兑换|商店|获取|掉落|消耗|奖励|详情|剧情')
_NEAR_X, _NEAR_Y = .14, .09
_ROW_TOLERANCE = .035
_CYCLE_DAYS = 366  # Leap year preserves a valid yearless February 29.


def _text(box):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', box.name or ''))


@dataclass(frozen=True)
class _Period:
    start: tuple[int, int]
    end: tuple[int, int]
    year: int | None = None
    end_year: int | None = None


def _period(text):
    found = list(_DATE_RANGE.finditer(text))
    if len(found) != 1:
        return None
    match = found[0]
    start = int(match['sm']), int(match['sd'])
    end = int(match['em']), int(match['ed'])
    year = int(match['sy']) if match['sy'] else None
    end_year = int(match['ey']) if match['ey'] else None
    if year is None and end_year is not None:
        year = end_year - (end < start)
    if year is not None and end_year is None:
        end_year = year + (end < start)
    try:
        beginning = date(year or 2000, *start)
        ending = date(end_year or 2000, *end)
    except ValueError:
        return None
    if year is not None and ending < beginning:
        return None
    return _Period(start, end, year, end_year)


def _entry_label(box):
    text = _text(box)
    text = _DATE_RANGE.sub('', text)
    text = _CLOSED.sub('', text).strip('·:：-—()[]【】')
    return ('物资' in text and 2 <= len(text) <= 16
            and not _NOT_ENTRY.search(text))


def _center(box, width, height):
    return (box.x + box.width / 2) / width, (box.y + box.height / 2) / height


def _nearby_owner(box, entries, width, height):
    """A badge belongs to one nearby entry, never every entry on that page."""
    center = _center(box, width, height)
    distances = []
    for index, entry in enumerate(entries):
        target = _center(entry, width, height)
        dx, dy = abs(center[0] - target[0]), abs(center[1] - target[1])
        if dx <= _NEAR_X and dy <= _NEAR_Y:
            distances.append(((dx / _NEAR_X) ** 2 + (dy / _NEAR_Y) ** 2, index))
    distances.sort()
    if not distances or (len(distances) > 1 and abs(distances[0][0] - distances[1][0]) < 1e-8):
        return None
    return distances[0][1]


def _closed_on_other_mode(badge, entry, boxes, width, height):
    """Keep a challenge/story mode's closed badge on its own card.

    Adjacent mode cards can lie just inside the supply badge neighbourhood.
    Their readable titles provide ownership before distance to supplies alone.
    Only same-row mode controls compete; headings/progress rows do not.
    """
    bx, by = _center(badge, width, height)
    ex, ey = _center(entry, width, height)
    entry_distance = ((bx - ex) / _NEAR_X) ** 2 + ((by - ey) / _NEAR_Y) ** 2
    for box in boxes:
        text = _CLOSED.sub('', _DATE_RANGE.sub('', _text(box))).strip('·:：-—()[]【】')
        if (not 2 <= len(text) <= 16
                or not fixed_text_matches(text, '挑战模式', '剧情模式')
                or _NOT_ENTRY.search(text.replace('剧情', ''))):
            continue
        x, y = _center(box, width, height)
        if abs(y - ey) > _ROW_TOLERANCE or abs(x - bx) > _NEAR_X or abs(y - by) > _NEAR_Y:
            continue
        distance = ((bx - x) / _NEAR_X) ** 2 + ((by - y) / _NEAR_Y) ** 2
        if distance < entry_distance - 1e-8:
            return True
    return False


def _spatial_ranks(entries, width, height):
    """Small baseline offsets still count as a horizontal row."""
    positions = sorted((_center(box, width, height)[1], _center(box, width, height)[0], index)
                       for index, box in enumerate(entries))
    ranks, row, row_top = {}, -1, None
    for y, x, index in positions:
        if row_top is None or y - row_top > _ROW_TOLERANCE:
            row += 1
            row_top = y
        ranks[index] = row, x
    return ranks


def _latter_part_ranks(boxes, entries, width, height):
    """Accept a challenge 下篇 label, including adjacent split OCR words."""
    markers = []
    challenges = [box for box in boxes if fixed_text_matches(_text(box), '挑战模式')]
    for box in boxes:
        text = _CLOSED.sub('', _text(box)).strip('·・•:：-—')
        if '上篇' in text:
            continue
        if fixed_text_matches(text, '挑战模式') and fixed_text_matches(text, '下篇'):
            markers.append(box)
        elif fixed_text_matches(text, '下篇'):
            x, y = _center(box, width, height)
            if any(abs(_center(label, width, height)[0] - x) <= .12
                   and abs(_center(label, width, height)[1] - y) <= .065
                   for label in challenges):
                markers.append(box)
    ranks = {}
    for index, entry in enumerate(entries):
        x, y = _center(entry, width, height)
        nearby = []
        for marker in markers:
            mx, my = _center(marker, width, height)
            dx, dy = abs(x - mx), abs(y - my)
            if dx <= .35 and dy <= .35:
                nearby.append(dx * dx + dy * dy)
        ranks[index] = (1, -min(nearby)) if nearby else (0, 0)
    return ranks


def _date_ranks(periods):
    """Order MM.DD ranges across New Year using their shortest annual arc."""
    explicit = [item for item in periods if item.year is not None]
    if explicit:
        # If one label includes a year, place yearless labels in the nearest
        # annual occurrence. This remains independent of today's date.
        anchor = max(date(item.year, *item.start) for item in explicit)
        ranks = []
        for item in periods:
            if item.year is not None:
                beginning = date(item.year, *item.start)
                ending = date(item.end_year, *item.end)
            else:
                options = []
                for year in range(anchor.year - 1, anchor.year + 2):
                    try:
                        options.append(date(year, *item.start))
                    except ValueError:
                        continue
                if not options:
                    return None
                beginning = min(options, key=lambda candidate: abs((candidate - anchor).days))
                try:
                    ending = date(beginning.year + (item.end < item.start), *item.end)
                except ValueError:
                    return None
            ranks.append((beginning.toordinal(), ending.toordinal()))
        return ranks
    starts = [date(2000, *item.start).timetuple().tm_yday for item in periods]
    unique = sorted(set(starts))
    # The longest empty interval is the year boundary for these adjacent
    # event phases, so 01.05 is newer than 12.20 rather than older.
    gaps = [(unique[(index + 1) % len(unique)] - value) % _CYCLE_DAYS
            for index, value in enumerate(unique)]
    boundary = max(range(len(unique)), key=lambda index: gaps[index])
    origin = unique[(boundary + 1) % len(unique)]
    return [((start - origin) % _CYCLE_DAYS,
             (start - origin) % _CYCLE_DAYS
             + (date(2000, *item.end).timetuple().tm_yday - start) % _CYCLE_DAYS)
            for start, item in zip(starts, periods)]


def select_supply_entry(boxes, width, height, *, candidates=None) -> Box | None:
    """Return the newest entry without a nearby closed badge, or ``None``.

    ``boxes`` must contain the whole current OCR observation, including date
    and availability badges. Explicit ``candidates`` are caller-verified
    clickable entries, which may be chapter names instead of supply labels.
    Without them, progress, explanation and exchange labels are excluded.
    Date/state badges are associated only within 14% width and 9% height of
    a label centre. A known period outranks an unknown/conflicting date. For
    equal or unknown dates, prefer proximity to 挑战模式·下篇, then bottom/right.
    """
    if width <= 0 or height <= 0:
        return None
    boxes = list(boxes or [])
    entries = list(candidates) if candidates is not None else [box for box in boxes if _entry_label(box)]
    # OCR may report the same label in both a full-frame and cropped read.
    seen, unique = set(), []
    for box in entries:
        key = box.x, box.y, box.width, box.height, _text(box)
        if key not in seen and box.width > 0 and box.height > 0:
            unique.append(box)
            seen.add(key)
    entries = unique
    if not entries:
        return None
    closed, periods = set(), [set() for _ in entries]
    for index, entry in enumerate(entries):
        text = _text(entry)
        if _CLOSED.search(text):
            closed.add(index)
        if (period := _period(text)) is not None:
            periods[index].add(period)
    for box in boxes:
        text = _text(box)
        is_closed, period = bool(_CLOSED.search(text)), _period(text)
        if not is_closed and period is None:
            continue
        owner = _nearby_owner(box, entries, width, height)
        if owner is not None:
            if is_closed and not _closed_on_other_mode(box, entries[owner], boxes, width, height):
                closed.add(owner)
            if period is not None:
                periods[owner].add(period)
    opened = [index for index in range(len(entries)) if index not in closed]
    if not opened:
        return None
    spatial = _spatial_ranks(entries, width, height)
    latter_part = _latter_part_ranks(boxes, entries, width, height)
    dated = [index for index in opened if len(periods[index]) == 1]
    dates = _date_ranks([next(iter(periods[index])) for index in dated]) if dated else None
    date_order = {index: (1, rank) for index, rank in zip(dated, dates)} if dates is not None else {}
    chosen = max(opened, key=lambda index: (
        date_order.get(index, (0, (0, 0))), latter_part[index], spatial[index]))
    return entries[chosen]
