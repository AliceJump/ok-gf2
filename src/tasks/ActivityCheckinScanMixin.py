"""Generic scanner for recurring limited-time check-in event UIs.

Used by EventRewardTask (限时活动签到) both standalone in the GUI and as the
first module of DailyRoutineTask. Opens the in-game 活动 popup once, scrolls
through the left-hand event list, and checks candidate entries (marked with an
orange-red exclamation badge, calendar icon, known check-in alias, or already
selected) for two recurring check-in layouts regardless of event title:

1. Vertical milestone list (e.g. 战前补给, 超心选速递, 回响计划):
   ascending 01..14 day column paired with 领取 / 未达成 / 已领取 actions.
2. Horizontal multi-day card strip (e.g. 荣光议程):
   horizontal ascending 01..14 cards where claimed cards are dimmed and the
   earliest unclaimed glowing card is clicked directly.

Any unrecognized UI is skipped with zero clicks. Any claim failure, modal
blocker, or timeout records a warning and skips cleanly without blocking
subsequent daily modules or account switching.
"""

from functools import lru_cache
from pathlib import Path
import re
import time
from statistics import median

import cv2
import numpy as np
from ok import Box
from ok.task.exceptions import FinishedException, TaskDisabledException

from src.core.exceptions import SessionStopException
from src.tasks.FixedText import fixed_text_matches, normalize_text
from src.tasks.ShopRewardMixin import is_featured_contract_copy
from src.tasks.UiGeometry import reference_frame

CHECKIN_SCAN_MODULE = 'activity_checkins'
CHECKIN_SCAN_LABEL = '限时活动签到'
KNOWN_CHECKIN_ALIASES = ('战前补给', '超心选速递', '回响计划', '荣光议程')

NAV_BAR = (.55, .82, .87, 1.0)
NOVICE_TAB = (.04, .14, .13, .29)
EVENT_TAB = (.12, .14, .23, .29)
SIDEBAR_LIST = (.04, .26, .225, .86)
SIDEBAR_ICON_ROI = (0.0, 105 / 720, 391 / 1280, 1.0)
CONTENT_AREA = (.23, .14, .95, .92)
MODAL_CHECK_ROI = (.24, .16, .92, .90)

VERTICAL_DAY_COL = (.52, .20, .66, .82)
VERTICAL_ACTION_COL = (.72, .20, .92, .82)
HORIZONTAL_NUM_BAND = (.28, .22, .93, .65)

REWARD_TITLE_ROI = (.20, .06, .80, .25)
REWARD_CLOSE_ROI = (.18, .58, .82, 1.0)

DAY_NUMBER_RE = re.compile(r'0[1-9]|1[0-4]')
SIDEBAR_NAME_RE = re.compile(r'[\u4e00-\u9fffA-Za-z][\u4e00-\u9fffA-Za-z·：:0-9]{1,17}')
FORBIDDEN_EVENT_RE = re.compile(r'充值|首充|累充|礼包|商店|商城|购买|招募|采购|抽卡|月卡|合约|巡录|特惠|特供')
UNAVAILABLE_STATES = ('已领取', '明日可领', '未达成', '今日已领取', '今日已领', '已完成')
LOADING_LABELS = ('加载中', '资源加载中', '正在加载', '通信中')
MODAL_BLOCK_LABELS = (
    '确认', '确定', '取消', '购买', '充值', '支付', '温馨提示',
    '确认购买', '立即解锁', '招募', '十次招募', '单次招募',
)


@lru_cache(maxsize=4)
def _event_template(name):
    path = Path(__file__).resolve().parents[2] / 'assets/images/event_rewards' / (name + '.png')
    if not path.is_file():
        return None
    return cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)


def event_template_boxes(frame, name, region, *, green_mask=False):
    """Locate bundled sidebar calendar icon templates across PC resolutions."""
    template = _event_template(name)
    if (template is None or not isinstance(frame, np.ndarray) or frame.ndim != 3
            or min(frame.shape[:2]) < 360):
        return []
    height, width = frame.shape[:2]
    normalized = reference_frame(frame, (1280, 720))
    if normalized is None:
        return []
    view_height, view_width = normalized.shape[:2]
    x1, y1, x2, y2 = (min(view_width, max(0, round(region[0] * view_width))),
                       min(view_height, max(0, round(region[1] * view_height))),
                       min(view_width, max(0, round(region[2] * view_width))),
                       min(view_height, max(0, round(region[3] * view_height))))
    crop = normalized[y1:y2, x1:x2]
    if min(crop.shape[:2]) <= 0:
        return []
    match_crop = cv2.GaussianBlur(crop, (3, 3), .75) if green_mask else crop
    candidates = []
    for scale in (1., .9, 1.1):
        target = cv2.resize(template, None, fx=scale, fy=scale)
        th, tw = target.shape[:2]
        if crop.shape[0] < th or crop.shape[1] < tw:
            continue
        mask = None
        if green_mask:
            green = cv2.inRange(target, (0, 200, 0), (80, 255, 80))
            mask = cv2.erode(255 - green, np.ones((3, 3), dtype=np.uint8))
            if not np.any(mask):
                continue
            target = cv2.GaussianBlur(target, (3, 3), .75)
        result = cv2.matchTemplate(match_crop, target, cv2.TM_CCOEFF_NORMED, mask=mask)
        result = np.nan_to_num(result, nan=0, posinf=0, neginf=0)
        for _ in range(8):
            _, score, _, (x, y) = cv2.minMaxLoc(result)
            if score < .90:
                break
            candidates.append((score, x, y, tw, th))
            result[max(0, y - th // 2):y + th // 2 + 1,
                   max(0, x - tw // 2):x + tw // 2 + 1] = 0
    selected = []
    for candidate in sorted(candidates, reverse=True):
        _, x, y, tw, th = candidate
        duplicate = False
        for _, sx, sy, sw, sh in selected:
            overlap = max(0, min(x + tw, sx + sw) - max(x, sx)) * max(
                0, min(y + th, sy + sh) - max(y, sy))
            if overlap > .6 * min(tw * th, sw * sh):
                duplicate = True
                break
        if not duplicate:
            selected.append(candidate)
        if len(selected) >= 8:
            break
    return [Box((x1 + x) * width / view_width, (y1 + y) * height / view_height,
                tw * width / view_width, th * height / view_height, name=name)
            for _, x, y, tw, th in selected]


def _valid_bgr_frame(frame):
    return (isinstance(frame, np.ndarray) and frame.ndim == 3
            and frame.shape[2] >= 3 and frame.shape[0] >= 200 and frame.shape[1] >= 320)


def _boxes_in(boxes, width, height, region, *labels):
    left, top, right, bottom = region
    result = []
    for box in boxes or ():
        cx = (box.x + box.width / 2) / width
        cy = (box.y + box.height / 2) / height
        if left <= cx <= right and top <= cy <= bottom and (not labels or normalize_text(box.name) in labels):
            result.append(box)
    return result


def _has_modal_blocker(boxes, width, height):
    return [box for box in _boxes_in(boxes, width, height, MODAL_CHECK_ROI)
            if fixed_text_matches(box.name, *MODAL_BLOCK_LABELS)]


def _orange_red_ratio(hsv_patch):
    if hsv_patch.size == 0:
        return 0.0, 0
    h = hsv_patch[:, :, 0]
    s = hsv_patch[:, :, 1]
    v = hsv_patch[:, :, 2]
    mask = ((h <= 22) | (h >= 165)) & (s >= 130) & (v >= 140)
    return float(mask.mean()), int(mask.sum())


def _warm_glow_ratio(hsv_patch):
    if hsv_patch.size == 0:
        return 0.0
    h = hsv_patch[:, :, 0]
    s = hsv_patch[:, :, 1]
    v = hsv_patch[:, :, 2]
    mask = (h >= 8) & (h <= 32) & (s >= 85) & (v >= 125)
    return float(mask.mean())


def _vivid_glow_ratio(hsv_patch):
    if hsv_patch.size == 0:
        return 0.0
    s = hsv_patch[:, :, 1]
    v = hsv_patch[:, :, 2]
    mask = (s >= 110) & (v >= 135)
    return float(mask.mean())


def _normalize_sidebar_label(raw_name):
    name = normalize_text(raw_name)
    # Leading icon strokes next to Chinese titles occasionally get merged as a single ASCII letter (e.g. N霁色协约).
    return re.sub(r'^[A-Za-z](?=[\u4e00-\u9fff]{2,})', '', name)


def inspect_sidebar_entries(boxes, width, height, frame=None):
    """Extract sidebar event rows with badge, calendar-icon, and selection signals."""
    raw_items = []
    for box in _boxes_in(boxes, width, height, SIDEBAR_LIST):
        name = _normalize_sidebar_label(box.name)
        if name in ('新手', '活动', '新'):
            continue
        if not SIDEBAR_NAME_RE.fullmatch(name):
            continue
        raw_items.append((name, box))
    raw_items.sort(key=lambda item: item[1].y)

    # Deduplicate rows that sit on virtually the same y coordinate.
    items = []
    for name, box in raw_items:
        cy = box.y + box.height / 2
        if items and abs(cy - (items[-1][1].y + items[-1][1].height / 2)) < height * 0.025:
            continue
        items.append((name, box))

    calendar_ys = []
    hsv = gray = None
    fh = fw = 0
    if _valid_bgr_frame(frame):
        fh, fw = frame.shape[:2]
        bgr = frame[:, :, :3]
        hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        for tpl in ('seven_day_light', 'seven_day_dark'):
            for match in event_template_boxes(bgr, tpl, SIDEBAR_ICON_ROI, green_mask=True):
                calendar_ys.append((match.y + match.height / 2) / fh)

    entries = []
    for name, box in items:
        rel_cy = (box.y + box.height / 2) / height
        has_badge = False
        has_calendar = any(abs(rel_cy - cy) <= 0.032 for cy in calendar_ys)
        selected = False
        if hsv is not None and gray is not None:
            cy_px = round(rel_cy * fh)
            by1, by2 = max(0, cy_px - round(0.028 * fh)), min(fh, cy_px + round(0.028 * fh))
            bx1, bx2 = round(0.180 * fw), round(0.225 * fw)
            ratio, px_count = _orange_red_ratio(hsv[by1:by2, bx1:bx2])
            has_badge = ratio >= 0.025 and px_count >= 12

            sy1, sy2 = max(0, cy_px - round(0.018 * fh)), min(fh, cy_px + round(0.018 * fh))
            sx1, sx2 = round(0.135 * fw), round(0.185 * fw)
            bg_luma = float(gray[sy1:sy2, sx1:sx2].mean()) if sy2 > sy1 and sx2 > sx1 else 0.0
            ly1, ly2 = max(0, cy_px - round(0.025 * fh)), min(fh, cy_px + round(0.025 * fh))
            lx1, lx2 = round(0.030 * fw), round(0.046 * fw)
            bar_ratio, _ = _orange_red_ratio(hsv[ly1:ly2, lx1:lx2])
            selected = bg_luma >= 120.0 and bar_ratio >= 0.10

        forbidden = bool(FORBIDDEN_EVENT_RE.search(name))
        is_alias = name in KNOWN_CHECKIN_ALIASES
        candidate = (not forbidden) and (
            has_badge or has_calendar or is_alias or selected or not _valid_bgr_frame(frame)
        )
        entries.append({
            'name': name,
            'box': box,
            'rel_cy': rel_cy,
            'has_badge': has_badge,
            'has_calendar': has_calendar,
            'selected': selected,
            'forbidden': forbidden,
            'is_alias': is_alias,
            'candidate': candidate,
        })
    return entries


def _action_button_looks_enabled(frame, box, width, height):
    if not _valid_bgr_frame(frame):
        return True
    fh, fw = frame.shape[:2]
    x1 = max(0, round((box.x / width - 0.012) * fw))
    x2 = min(fw, round(((box.x + box.width) / width + 0.012) * fw))
    y1 = max(0, round((box.y / height - 0.008) * fh))
    y2 = min(fh, round(((box.y + box.height) / height + 0.008) * fh))
    if x2 <= x1 or y2 <= y1:
        return True
    hsv = cv2.cvtColor(frame[y1:y2, x1:x2, :3], cv2.COLOR_BGR2HSV)
    mean_s = float(hsv[:, :, 1].mean())
    red_or_warm = float((((hsv[:, :, 0] <= 28) | (hsv[:, :, 0] >= 162))
                         & (hsv[:, :, 1] >= 70) & (hsv[:, :, 2] >= 75)).mean())
    return mean_s >= 25.0 or red_or_warm >= 0.12


def detect_vertical_checkin_claim(boxes, width, height, frame=None):
    """Detect vertical 01..14 + 领取/未达成 check-in lists (e.g. 战前补给, 回响计划).

    Returns:
      ('claim', day_str, claim_box) when a valid claimable row is found;
      ('done', None, None) when a valid vertical list has only unavailable rows;
      ('blocked', None, None) when a modal/payment blocker is visible;
      ('none', None, None) when the page is not a vertical check-in list.
    """
    if _has_modal_blocker(boxes, width, height):
        return 'blocked', None, None

    day_boxes = [box for box in _boxes_in(boxes, width, height, VERTICAL_DAY_COL)
                 if DAY_NUMBER_RE.fullmatch(normalize_text(box.name))]
    if len(day_boxes) < 2:
        return 'none', None, None
    day_boxes.sort(key=lambda b: b.y)
    xs = [(b.x + b.width / 2) / width for b in day_boxes]
    if max(xs) - min(xs) > 0.045:
        return 'none', None, None
    nums = [int(normalize_text(b.name)) for b in day_boxes]
    if any(nums[i] >= nums[i + 1] for i in range(len(nums) - 1)):
        return 'none', None, None

    states = [
        box for box in _boxes_in(boxes, width, height, VERTICAL_ACTION_COL)
        if fixed_text_matches(box.name, '领取') or fixed_text_matches(box.name, *UNAVAILABLE_STATES)
    ]
    paired = []
    for day_box in day_boxes:
        day_cy = day_box.y + day_box.height / 2
        row_states = [st for st in states
                      if abs((st.y + st.height / 2) - day_cy) <= height * 0.038]
        if len(row_states) == 1:
            paired.append((normalize_text(day_box.name), day_box, row_states[0]))
    if len(paired) < 2:
        return 'none', None, None

    for day_str, _day_box, action_box in paired:
        if fixed_text_matches(action_box.name, '领取') and not fixed_text_matches(action_box.name, *UNAVAILABLE_STATES):
            if _action_button_looks_enabled(frame, action_box, width, height):
                return 'claim', day_str, action_box
            return 'none', None, None

    return 'done', None, None


def detect_horizontal_card_checkin_claim(boxes, width, height, frame=None, *, allow_badge_probe=False):
    """Detect horizontal ascending 01..14 card check-in UIs (e.g. 荣光议程).

    Returns:
      ('claim', day_str, click_box) when the earliest unclaimed card clearly glows;
      ('probe_claim', day_str, click_box) when no glow is visible yet allow_badge_probe is True;
      ('done', None, None) when a valid horizontal card row has no claimable card;
      ('blocked', None, None) when a modal/payment blocker is visible;
      ('none', None, None) when the page is not a horizontal card check-in UI.
    """
    if _has_modal_blocker(boxes, width, height):
        return 'blocked', None, None

    candidates = [box for box in _boxes_in(boxes, width, height, HORIZONTAL_NUM_BAND)
                  if DAY_NUMBER_RE.fullmatch(normalize_text(box.name))]
    if len(candidates) < 3:
        return 'none', None, None

    # Group into horizontal bands within 0.045 * height and pick the largest band.
    best_row = []
    for anchor in candidates:
        ay = (anchor.y + anchor.height / 2) / height
        row = [b for b in candidates if abs(((b.y + b.height / 2) / height) - ay) <= 0.045]
        if len(row) > len(best_row):
            best_row = row
    if len(best_row) < 3:
        return 'none', None, None

    best_row.sort(key=lambda b: b.x)
    nums = [int(normalize_text(b.name)) for b in best_row]
    if len(set(nums)) != len(nums) or any(nums[i] >= nums[i + 1] for i in range(len(nums) - 1)):
        return 'none', None, None

    cxs = [(b.x + b.width / 2) / width for b in best_row]
    steps = [cxs[i + 1] - cxs[i] for i in range(len(cxs) - 1)]
    if min(steps) < 0.04 or max(steps) > 0.16:
        return 'none', None, None
    if max(steps) / max(min(steps), 1e-6) > 2.3:
        return 'none', None, None

    step_x = median(steps)

    def make_card_target(num_box):
        cx = num_box.x + num_box.width / 2
        cy = min(height * 0.86, num_box.y + num_box.height + height * 0.105)
        bw = max(num_box.width, round(width * min(step_x * 0.6, 0.05)))
        bh = round(height * 0.10)
        return Box(round(cx - bw / 2), round(cy - bh / 2), bw, bh,
                   name=f'签到卡片{normalize_text(num_box.name)}')

    if not _valid_bgr_frame(frame):
        if allow_badge_probe:
            return 'probe_claim', normalize_text(best_row[0].name), make_card_target(best_row[0])
        return 'done', None, None

    fh, fw = frame.shape[:2]
    bgr = frame[:, :, :3]
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    half_w = min(step_x * 0.44, 0.040)

    cards = []
    for box in best_row:
        cx_rel = (box.x + box.width / 2) / width
        ntop_rel = box.y / height
        nbot_rel = (box.y + box.height) / height
        x1 = max(0, round((cx_rel - half_w) * fw))
        x2 = min(fw, round((cx_rel + half_w) * fw))

        by1 = max(0, round((nbot_rel + 0.015) * fh))
        by2 = min(fh, round((nbot_rel + 0.175) * fh))
        body_gray = gray[by1:by2, x1:x2]
        body_hsv = hsv[by1:by2, x1:x2]
        body_luma = float(body_gray.mean()) if body_gray.size else 0.0
        bright_bg = float(((body_hsv[:, :, 2] >= 170) & (body_hsv[:, :, 1] <= 50)).mean()) if body_hsv.size else 0.0

        ty1 = max(0, round((ntop_rel - 0.038) * fh))
        ty2 = min(fh, round((ntop_rel - 0.004) * fh))
        hy1 = max(0, round((ntop_rel - 0.008) * fh))
        hy2 = min(fh, round((nbot_rel + 0.008) * fh))
        ly1 = max(0, round((nbot_rel + 0.235) * fh))
        ly2 = min(fh, round((nbot_rel + 0.295) * fh))

        top_hsv = hsv[ty1:ty2, x1:x2]
        hdr_hsv = hsv[hy1:hy2, x1:x2]
        bot_hsv = hsv[ly1:ly2, x1:x2]

        top_warm = _warm_glow_ratio(top_hsv)
        hdr_warm = _warm_glow_ratio(hdr_hsv)
        bot_warm = _warm_glow_ratio(bot_hsv)
        upper_warm = max(top_warm, hdr_warm)
        top_vivid = _vivid_glow_ratio(top_hsv)
        bot_vivid = _vivid_glow_ratio(bot_hsv)
        warm_glow = max(upper_warm, bot_warm)
        vivid_glow = max(top_vivid, bot_vivid)
        is_claimed = body_luma < 120.0 and bright_bg < 0.25

        cards.append({
            'day': normalize_text(box.name),
            'box': box,
            'is_claimed': is_claimed,
            'upper_warm': upper_warm,
            'lower_warm': bot_warm,
            'warm_glow': warm_glow,
            'top_vivid': top_vivid,
            'bot_vivid': bot_vivid,
            'vivid_glow': vivid_glow,
        })

    unclaimed = [card for card in cards if not card['is_claimed']]
    if not unclaimed:
        return 'done', None, None

    # Ascending-order guard: only the earliest unclaimed card is eligible to claim.
    target = unclaimed[0]
    others = unclaimed[1:]
    dual_warm = target['upper_warm'] >= 0.12 and target['lower_warm'] >= 0.08
    dual_vivid = target['top_vivid'] >= 0.15 and target['bot_vivid'] >= 0.10
    if others:
        other_warm_med = median(card['warm_glow'] for card in others)
        other_vivid_med = median(card['vivid_glow'] for card in others)
        other_upper_med = median(card['upper_warm'] for card in others)
        has_glow = (
            (dual_warm and target['warm_glow'] >= 0.15 and target['warm_glow'] - other_warm_med >= 0.10)
            or (dual_vivid and target['vivid_glow'] >= 0.20 and target['vivid_glow'] - other_vivid_med >= 0.12)
            or (target['upper_warm'] >= 0.35 and target['upper_warm'] - other_upper_med >= 0.25)
        )
    else:
        has_glow = (
            (dual_warm and target['warm_glow'] >= 0.18)
            or (dual_vivid and target['vivid_glow'] >= 0.22)
            or target['upper_warm'] >= 0.38
        )

    if has_glow:
        return 'claim', target['day'], make_card_target(target['box'])
    if allow_badge_probe:
        return 'probe_claim', target['day'], make_card_target(target['box'])
    return 'done', None, None


class ActivityCheckinScanMixin:
    checkin_scan_timeout = 60.0
    checkin_event_timeout = 12.0
    checkin_claim_wait_seconds = 4.5
    checkin_max_scrolls = 6
    checkin_max_claims_per_event = 7

    def _checkin_warn(self, warnings, message):
        warnings.append(message)
        logger = getattr(self, 'log_warning', None)
        if callable(logger):
            logger(f'{CHECKIN_SCAN_LABEL}：{message}')
        else:
            log_info = getattr(self, 'log_info', None)
            if callable(log_info):
                log_info(f'{CHECKIN_SCAN_LABEL}（警告）：{message}')

    def _checkin_panel_open(self, boxes):
        return (len(_boxes_in(boxes, self.width, self.height, EVENT_TAB, '活动')) == 1
                and len(_boxes_in(boxes, self.width, self.height, NOVICE_TAB, '新手')) == 1)

    def _checkin_wait_and_close_reward(self, deadline, *, event_name, day_str):
        """Wait for a claim's reward dialog and close it. Returns 'claimed', 'blocked', or 'timeout'."""
        wait_until = min(deadline, time.monotonic() + self.checkin_claim_wait_seconds)
        reward_seen = False
        close_clicks = 0
        while time.monotonic() < wait_until:
            self.sleep(.25)
            if time.monotonic() >= wait_until:
                break
            self.next_frame()
            boxes = self.ocr() or []
            if _has_modal_blocker(boxes, self.width, self.height):
                return 'blocked'
            rewards = [box for box in _boxes_in(boxes, self.width, self.height, REWARD_TITLE_ROI)
                       if fixed_text_matches(box.name, '获得道具', '获得奖励')]
            closes = [box for box in _boxes_in(boxes, self.width, self.height, REWARD_CLOSE_ROI)
                      if self.popup_close_pattern.search(normalize_text(box.name))]
            if rewards:
                reward_seen = True
            if reward_seen and len(closes) == 1 and close_clicks < 2:
                close_clicks += 1
                self.click(closes[0], after_sleep=.6)
                continue
            if reward_seen and not rewards and not closes:
                return 'claimed'
            if not reward_seen and len(closes) == 1 and self._checkin_panel_open(boxes) is False:
                # Some minimal reward popups show only the bottom close hint without a title.
                reward_seen = True
                close_clicks += 1
                self.click(closes[0], after_sleep=.6)
                continue
        return 'claimed' if reward_seen else 'timeout'

    def _checkin_handle_selected_event(self, entry, deadline, claimed, warnings):
        """Inspect the active event page and claim supported check-in rewards safely."""
        name = entry['name']
        event_deadline = min(deadline, time.monotonic() + self.checkin_event_timeout)
        tried_days = set()
        event_claimed = 0
        select_clicks = 0
        left_panel_recovered = False
        had_badge = bool(entry.get('has_badge'))
        exit_status = 'ok'

        while time.monotonic() < event_deadline and event_claimed < self.checkin_max_claims_per_event:
            self.sleep(.2)
            if time.monotonic() >= event_deadline:
                break
            self.next_frame()
            boxes = self.ocr() or []
            frame = getattr(self, 'frame', None)
            if self.has_recovery_popup(boxes):
                if not self.dismiss_popup_step(boxes, attempt=0, allow_blank=True):
                    self._checkin_warn(warnings, f'{name}：出现未关闭公告，已跳过')
                    exit_status = 'abort_scan'
                    break
                continue
            if _boxes_in(boxes, self.width, self.height, (0, 0, 1, 1), *LOADING_LABELS):
                self.sleep(.3)
                continue
            if not self._checkin_panel_open(boxes):
                if not left_panel_recovered:
                    left_panel_recovered = True
                    self.back(after_sleep=.6)
                    continue
                self._checkin_warn(warnings, f'{name}：切换后离开活动面板，已跳过')
                exit_status = 'left_panel'
                break

            # Verify the sidebar selection (by bright highlight bar or right-hand title match).
            sidebar_now = inspect_sidebar_entries(boxes, self.width, self.height, frame=frame)
            matched_row = next((item for item in sidebar_now if item['name'] == name), None)
            if matched_row is None:
                matched_row = next(
                    (item for item in sidebar_now
                     if item['selected'] and abs(item['rel_cy'] - entry['rel_cy']) <= 0.03),
                    None,
                )
            if matched_row is not None and matched_row['has_badge']:
                had_badge = True
            title_matches = bool(_boxes_in(boxes, self.width, self.height, CONTENT_AREA, name))
            is_selected = title_matches or (matched_row is not None and matched_row['selected'])
            if not is_selected:
                if matched_row is not None and select_clicks < 2:
                    select_clicks += 1
                    self.click(matched_row['box'], after_sleep=.8)
                    continue
                if select_clicks > 0:
                    self._checkin_warn(warnings, f'{name}：未能确认已切换至该活动页，已跳过')
                break

            v_kind, v_day, v_target = detect_vertical_checkin_claim(boxes, self.width, self.height, frame=frame)
            if v_kind == 'blocked':
                self._checkin_warn(warnings, f'{name}：出现确认或消费控件，已跳过')
                break
            if v_kind == 'claim':
                if v_day in tried_days:
                    self._checkin_warn(warnings, f'{name}：第 {v_day} 项领取后仍未消退，已跳过')
                    break
                tried_days.add(v_day)
                self.click(v_target, after_sleep=.7)
                outcome = self._checkin_wait_and_close_reward(event_deadline, event_name=name, day_str=v_day)
                if outcome == 'claimed':
                    event_claimed += 1
                    continue
                if outcome == 'blocked':
                    self._checkin_warn(warnings, f'{name}：点击第 {v_day} 项领取后出现确认/消费弹窗，已跳过')
                    self.back(after_sleep=.5)
                    break
                self._checkin_warn(warnings, f'{name}：点击第 {v_day} 项领取后未确认奖励弹窗，已跳过')
                break
            if v_kind == 'done':
                break

            # For horizontal card strips (no explicit 领取 button text), once we have
            # claimed at least one card and the sidebar's orange notification badge
            # disappears, all claimable days are already collected — stop cleanly
            # instead of poking the next locked card.
            if event_claimed > 0 and had_badge and matched_row is not None and not matched_row['has_badge']:
                break

            allow_probe = bool(
                (matched_row['has_badge'] and matched_row['has_calendar'])
                if matched_row is not None
                else (entry['has_badge'] and entry['has_calendar'])
            ) and event_claimed == 0
            h_kind, h_day, h_target = detect_horizontal_card_checkin_claim(
                boxes, self.width, self.height, frame=frame, allow_badge_probe=allow_probe
            )
            if h_kind == 'blocked':
                self._checkin_warn(warnings, f'{name}：出现确认或消费控件，已跳过')
                break
            if h_kind in ('claim', 'probe_claim'):
                if h_day in tried_days:
                    self._checkin_warn(warnings, f'{name}：卡片 {h_day} 点击后仍保持高亮，已跳过')
                    break
                tried_days.add(h_day)
                self.click(h_target, after_sleep=.7)
                outcome = self._checkin_wait_and_close_reward(event_deadline, event_name=name, day_str=h_day)
                if outcome == 'claimed':
                    event_claimed += 1
                    continue
                if outcome == 'blocked':
                    self._checkin_warn(warnings, f'{name}：点击卡片 {h_day} 后出现确认/消费弹窗，已跳过')
                    self.back(after_sleep=.5)
                    break
                self._checkin_warn(warnings, f'{name}：点击卡片 {h_day} 后未确认奖励弹窗，已跳过')
                break
            # Neither vertical list nor horizontal card check-in (or already done): 0 clicks, skip quietly.
            break

        if event_claimed > 0:
            claimed.append(name)
            self.log_info(f'{CHECKIN_SCAN_LABEL}：已领取「{name}」（{event_claimed} 项）')
        return exit_status

    def _finish_activity_checkins(self, *, scanned, claimed, warnings, close_panel, deadline):
        if close_panel:
            self.back(after_sleep=.6)
        remaining = max(5.0, deadline - time.monotonic())
        returned_home = self.ensure_main(time_out=min(20.0, remaining)) is True
        if not returned_home:
            self._checkin_warn(warnings, '扫完活动页后未能确认返回导航页')
        if claimed and warnings:
            detail = f"已领取：{'、'.join(claimed)}；警告：{'；'.join(warnings)}"
        elif claimed:
            detail = f"已领取：{'、'.join(claimed)}"
        elif warnings:
            detail = f"警告：{'；'.join(warnings)}"
        else:
            detail = '已扫描活动页，无可领签到项'
        self.info_set(CHECKIN_SCAN_LABEL, detail)
        if claimed:
            self.log_info(f'{CHECKIN_SCAN_LABEL}：{detail}')
        return {
            'scanned': scanned,
            'claimed': claimed,
            'warnings': warnings,
            'returned_home': returned_home,
            'detail': detail,
        }

    def collect_activity_checkins(self):
        """Scan the 活动 panel before daily modules and claim matching check-in UIs.

        Never raises ordinary failures into the daily pipeline; claim or UI errors
        become warnings so the routine continues without blocking.
        """
        if self.is_adb():
            return None
        self.info_set('current_task', CHECKIN_SCAN_LABEL)
        claimed = []
        warnings = []
        login_pending = bool(
            (getattr(self, '_home_login_session', None) or {}).get('pending')
            or getattr(self, '_home_startup_pending', False)
            or getattr(self, '_home_login_probe_remaining', 0) > 0
        )
        home_timeout = 120 if login_pending else 20
        try:
            home_ready = self.ensure_main(time_out=home_timeout) is True
        except (TaskDisabledException, FinishedException, SessionStopException):
            raise
        except Exception as error:
            warn_msg = f'活动签到扫描异常（{error}），已跳过'
            self._checkin_warn(warnings, warn_msg)
            return {'scanned': False, 'claimed': [], 'warnings': warnings, 'returned_home': False,
                    'detail': f'警告：{warn_msg}'}
        if not home_ready:
            self._checkin_warn(warnings, '未能确认导航页，本次跳过活动签到扫描')
            return {'scanned': False, 'claimed': [], 'warnings': warnings, 'returned_home': False,
                    'detail': '警告：未能确认导航页，本次跳过活动签到扫描'}
        deadline = time.monotonic() + self.checkin_scan_timeout

        entry_clicks = notices = shop_frames = 0
        shop_back_sent = False
        seen_panel = False
        panel_open = False
        scanned_complete = False
        visited = set()
        scrolled_to_top = False
        down_scrolls = 0
        last_sidebar_signature = None

        try:
            for _ in range(90):
                self.sleep(.2)
                if time.monotonic() >= deadline:
                    self._checkin_warn(warnings, '活动签到扫描已达时限，跳过剩余页签')
                    break
                self.next_frame()
                boxes = self.ocr() or []
                frame = getattr(self, 'frame', None)
                if time.monotonic() >= deadline:
                    self._checkin_warn(warnings, '活动签到扫描已达时限，跳过剩余页签')
                    break
                if self.has_recovery_popup(boxes):
                    if notices >= getattr(self, 'popup_recovery_limit', 6):
                        self._checkin_warn(warnings, '公告恢复次数已耗尽，跳过活动签到扫描')
                        break
                    if not self.dismiss_popup_step(boxes, attempt=notices, allow_blank=True):
                        self._checkin_warn(warnings, '公告未关闭，跳过活动签到扫描')
                        break
                    notices += 1
                    continue
                if _boxes_in(boxes, self.width, self.height, (0, 0, 1, 1), *LOADING_LABELS):
                    self.sleep(.3)
                    continue

                if not seen_panel:
                    controls = _has_modal_blocker(boxes, self.width, self.height)
                    if controls:
                        if (not entry_clicks and not shop_back_sent
                                and is_featured_contract_copy(boxes, controls, self.width, self.height)
                                and len(_boxes_in(boxes, self.width, self.height, (0, .27, .18, .42), '品质甄选')) == 1):
                            shop_frames += 1
                            if shop_frames >= 2:
                                shop_back_sent = True
                                self.back(after_sleep=.7)
                                self.ensure_main(time_out=5, esc=False)
                            continue
                        self._checkin_warn(warnings, '进入活动前出现未预期弹窗，跳过活动签到扫描')
                        break
                    shop_frames = 0

                if not self._checkin_panel_open(boxes):
                    panel_open = False
                    if seen_panel:
                        self._checkin_warn(warnings, '扫描中途离开活动面板，已跳过剩余活动')
                        break
                    entries = _boxes_in(boxes, self.width, self.height, NAV_BAR, '活动')
                    commissions = _boxes_in(boxes, self.width, self.height, NAV_BAR, '委托')
                    if (entry_clicks < 2 and len(entries) == len(commissions) == 1
                            and 0 < commissions[0].x - entries[0].x < self.width * .12
                            and abs(entries[0].y - commissions[0].y) < self.height * .04):
                        entry_clicks += 1
                        self.click(entries[0], after_sleep=1.0)
                    elif entry_clicks >= 2:
                        self._checkin_warn(warnings, '多次点击活动入口后仍未打开活动面板，跳过活动签到扫描')
                        break
                    continue

                seen_panel = True
                panel_open = True
                sidebar = inspect_sidebar_entries(boxes, self.width, self.height, frame=frame)
                if not sidebar:
                    continue

                if not scrolled_to_top:
                    scrolled_to_top = True
                    # Start from current top; inspect already-visible candidates first before scrolling.
                signature = tuple(item['name'] for item in sidebar)

                # Prioritize already-selected, then calendar-icon / known-alias entries, then other badged rows.
                unvisited = [item for item in sidebar if item['candidate'] and item['name'] not in visited]
                unvisited.sort(key=lambda item: (
                    0 if item['selected'] else 1,
                    0 if (item['has_calendar'] or item['is_alias']) else 1,
                    item['rel_cy'],
                ))
                if unvisited:
                    target = unvisited[0]
                    visited.add(target['name'])
                    if not target['selected']:
                        self.click(target['box'], after_sleep=.8)
                    status = self._checkin_handle_selected_event(target, deadline, claimed, warnings)
                    if status in ('abort_scan', 'left_panel'):
                        panel_open = status != 'left_panel'
                        break
                    continue

                if last_sidebar_signature is not None and signature == last_sidebar_signature:
                    scanned_complete = True
                    break
                if down_scrolls >= self.checkin_max_scrolls:
                    scanned_complete = True
                    break
                last_sidebar_signature = signature
                down_scrolls += 1
                self.scroll_relative(0.12, 0.56, -4)
                self.sleep(.55)
        except (TaskDisabledException, FinishedException, SessionStopException):
            raise
        except Exception as error:
            self._checkin_warn(warnings, f'活动签到扫描异常（{type(error).__name__}: {error}），已跳过')

        return self._finish_activity_checkins(
            scanned=scanned_complete,
            claimed=claimed,
            warnings=warnings,
            close_panel=panel_open,
            deadline=deadline,
        )
