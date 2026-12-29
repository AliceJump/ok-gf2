"""Bounded weekly reward flows via 委托 -> 周期订单 with defensive guards.

Navigates from the home bottom bar (委托 -> 周期订单) instead of custom home
backgrounds or simulated-combat carousel swiping, reads status directly from
the periodic-order cards when available, and jumps straight to the target mode.
"""

from functools import lru_cache
from pathlib import Path
import re
import time

from src.tasks.FixedText import fixed_pattern, normalize_text
from src.tasks.SupplySweepControls import sweep_controls

import cv2
import numpy as np
from ok import Box


def clean(text):
    return re.sub(r'\s+', '', text or '')


@lru_cache(maxsize=1)
def max_count_template():
    path = Path(__file__).resolve().parents[2] / 'assets/images/weekly_rewards/max_count.png'
    return cv2.imread(str(path))


def weekly_max_control(frame):
    """Maa's PC ALL icon, in its documented preparation-dialog ROI."""
    original = max_count_template()
    if original is None or not isinstance(frame, np.ndarray) or frame.ndim != 3:
        return None
    height, width = frame.shape[:2]
    if width < 640 or height < 360:
        return None
    # resource_pc overrides the base [260,108,760,502] rectangle.
    left, top = round(width * 221 / 1280), round(height * 101 / 720)
    crop = frame[top:round(height * 603 / 720), left:round(width * 981 / 1280), :3]
    green = cv2.inRange(original, (0, 200, 0), (100, 255, 100))
    mask = cv2.bitwise_not(green)
    candidates = []
    for multiplier in (1., .9, 1.1):
        scale = min(width / 1280, height / 720) * multiplier
        size = (round(original.shape[1] * scale), round(original.shape[0] * scale))
        if min(size) < 5 or size[0] > crop.shape[1] or size[1] > crop.shape[0]:
            continue
        template = cv2.resize(original, size)
        # Use the image's interpolation footprint, then retain only pixels
        # whose source neighbourhood is wholly unmasked. Nearest-neighbour
        # masks leak green-border mixtures into fractional-scale matching.
        scaled_mask = np.where(cv2.resize(mask, size, interpolation=cv2.INTER_LINEAR) == 255,
                               255, 0).astype(np.uint8)
        scores = cv2.matchTemplate(crop, template, cv2.TM_CCORR_NORMED, mask=scaled_mask)
        scores[~np.isfinite(scores)] = 0
        # Distinct matching controls are ambiguous. Suppress only the same
        # control's overlapping peaks, never return an arbitrary first match.
        for _ in range(3):
            _, score, _, point = cv2.minMaxLoc(scores)
            if score < .94:
                break
            x, y = point
            center = (left + x + size[0] / 2, top + y + size[1] / 2)
            overlapping = [
                idx for idx, item in enumerate(candidates)
                if abs(center[0] - item[0]) < max(size[0], item[2][0]) / 2
                and abs(center[1] - item[1]) < max(size[1], item[2][1]) / 2
            ]
            if not overlapping:
                candidates.append((*center, size, score))
            elif len(overlapping) == 1 and score > candidates[overlapping[0]][3]:
                candidates[overlapping[0]] = (*center, size, score)
            scores[max(0, y - size[1] // 2):y + size[1] // 2 + 1,
                   max(0, x - size[0] // 2):x + size[0] // 2 + 1] = 0
    if len(candidates) != 1:
        return None
    x, y, (w, h), score = candidates[0]
    return Box(round(x - w / 2), round(y - h / 2), w, h,
               name='最大次数', confidence=score)


class WeeklyRewardMixin:
    weekly_timeout = 120
    weekly_max_frames = 120
    weekly_claim_limit = 4

    # Regions observed across 1273x701, 1890x1005, and 3838x2133 (4K) captures.
    weekly_commission_entry_region = (0.50, 0.80, 0.90, 1.0)
    weekly_orders_tabs_region = (0.45, 0.0, 1.0, 0.14)
    weekly_orders_sidebar_region = (0.0, 0.08, 0.22, 0.65)
    weekly_orders_card_title_region = (0.18, 0.10, 0.45, 0.24)
    weekly_orders_card_go_region = (0.78, 0.26, 0.99, 0.44)
    weekly_orders_boss_hold_region = (0.74, 0.24, 0.99, 0.36)

    def _weekly_find(self, boxes, pattern, region=None):
        matches_text = pattern.search if isinstance(pattern, re.Pattern) else re.compile(pattern).fullmatch
        result = []
        for box in boxes:
            if not matches_text(normalize_text(box.name)):
                continue
            if region is not None:
                x, y = (box.x + box.width / 2) / self.width, (box.y + box.height / 2) / self.height
                if not (region[0] <= x <= region[2] and region[1] <= y <= region[3]):
                    continue
            result.append(box)
        return result

    def _weekly_one(self, boxes, pattern, region=None):
        result = self._weekly_find(boxes, pattern, region)
        return result[0] if len(result) == 1 else None

    def _weekly_read(self, deadline):
        self.sleep(.01)
        if time.monotonic() >= deadline:
            return None
        self.next_frame()
        boxes = self.ocr() or []
        return boxes if time.monotonic() < deadline else None

    def _weekly_click(self, target, key, attempts, deadline):
        count = attempts.get(key, 0)
        if target is None or count >= 4:
            return False
        self.sleep(.01)
        if time.monotonic() >= deadline:
            return False
        if count == 2:
            backend = getattr(getattr(self, 'executor', None), 'interaction', None)
            recover = getattr(backend, 'recover_stalled_menu', None)
            if callable(recover):
                try:
                    recover()
                except Exception:
                    pass
        attempts[key] = count + 1
        self.click(target, after_sleep=0.5 if count == 0 else 1.0)
        return True

    def _weekly_failed(self, label, reason):
        self.info_set(label, '未完成：' + reason)
        self.log_error(label + '：' + reason)
        self.screenshot('weekly_' + label + '_failed')
        return False

    def _weekly_done(self, label, message, deadline):
        remaining = deadline - time.monotonic()
        # BaseGfTask clamps its navigation timeout to at least 0.1 s.
        if remaining < .1:
            return self._weekly_failed(label, '返回导航前已达到周常步骤时限')
        self.ensure_main(time_out=remaining)
        if time.monotonic() >= deadline:
            return self._weekly_failed(label, '返回导航时已达到周常步骤时限')
        self.info_set(label, message)
        self.log_info(label + '：' + message)
        return True

    @staticmethod
    def _is_weekly_commission_task_text(box):
        text = normalize_text(getattr(box, 'name', '') or '')
        return bool(
            re.match(r'^(?:每日|周期)指标[:：]', text)
            or '情报购买' in text
            or '兑换情报拼图' in text
        )

    def _weekly_obstacle(self, boxes, deadline, attempts):
        """Return True to wait, False for a clear page, None to stop."""
        non_task_boxes = [box for box in boxes if not self._is_weekly_commission_task_text(box)]
        if (self._weekly_find(non_task_boxes, fixed_pattern('购买', '充值', '支付', '补充体力', '激化等级不足'))
                or self._weekly_find(
                    non_task_boxes,
                    r'购买|充值|支付|补充体力|兑换|激化等级不足|'
                    r'(?:是否|确认|确定).*(?:购买|充值|支付|补充|消耗|兑换)',
                )):
            return None
        # Plain toast messages like "挑战权限数量不足" (with no refill/confirm
        # dialog buttons) are informational and should not abort completion.
        if (self._weekly_find(non_task_boxes, r'.*(?:挑战权限|自律次数|体力).*(?:不足|补充)')
                and self._weekly_find(non_task_boxes, fixed_pattern('确认', '确定', '取消', '补充', '购买', '充值', '支付'))):
            return None
        if self.has_recovery_popup(boxes):
            count = attempts.get('notice', 0)
            if count >= 8 or time.monotonic() >= deadline:
                return None
            attempts['notice'] = count + 1
            return True if self.dismiss_popup_step(boxes, attempt=count, allow_blank=True) else None
        if self._weekly_find(boxes, fixed_pattern('资源加载中', '正在加载', '加载中', '连接中', '等级提升')):
            self.sleep(.5)
            return True
        return False

    def _weekly_dialog(self, boxes, *, allow_preparation=False):
        # A title/choice can remain readable while this foreground overlay
        # obscures its controls. Background 0/1 and an empty reward button row
        # cannot prove completion in that case. Expected preparation confirms
        # are the only exception; additional modal labels still veto them.
        pattern = (r'确定|(?:系统|温馨|安全|重要)?(?:提示|提醒)(?:[:：].*)?|警告|'
                   r'自选|选择奖励|奖励选择|请(?:选择|选取).*(?:奖励|道具|物品).*|'
                   r'请(?:在|从).*(?:奖励|道具|物品).*(?:选择|选取).*|'
                   r'开启|下一个|下一步|领取失败|操作失败|网络错误')
        if not allow_preparation:
            pattern += r'|确认|取消'
        fixed_controls = ('确定', '提示', '提醒', '警告', '选择奖励', '奖励选择',
                          '下一个', '下一步', '领取失败', '操作失败', '网络错误')
        if not allow_preparation:
            fixed_controls += ('确认', '取消')
        return bool(self._weekly_find(boxes, pattern)
                    or self._weekly_find(boxes, fixed_pattern(*fixed_controls)))

    def _weekly_on_orders_page(self, boxes):
        """True while on the 委托 screen (每日订单 / 周期订单 top tabs visible)."""
        return bool(self._weekly_find(boxes, fixed_pattern('每日订单', '周期订单'), self.weekly_orders_tabs_region))

    def _weekly_orders_boss_done(self, boxes):
        """Return True if 周期订单 explicitly confirms 0 remaining boss challenges."""
        # 1. Right-hand 常规挑战 card shows "持有 ... 0/3" (merged or split OCR boxes).
        hold_matches = self._weekly_find(boxes, r'(?:持有[:：]?)?(\d+)/(\d+)', self.weekly_orders_boss_hold_region)
        if len(hold_matches) == 1:
            pair = re.search(r'(\d+)/(\d+)', clean(hold_matches[0].name))
            if pair:
                have, cap = int(pair.group(1)), int(pair.group(2))
                if have == 0 and cap > 0:
                    return True
        # 2. Left sidebar 首领挑战 card shows "已挑战次数：3/3" (merged or split OCR boxes).
        sidebar_region = (0.0, 0.16, 0.22, 0.36)
        merged = self._weekly_find(boxes, r'已挑战次数[:：]?(\d+)/(\d+)', sidebar_region)
        if len(merged) == 1:
            pair = re.search(r'(\d+)/(\d+)', clean(merged[0].name))
            if pair:
                done, total = int(pair.group(1)), int(pair.group(2))
                if total > 0 and done >= total:
                    return True
        label_boxes = self._weekly_find(boxes, r'已挑战次数[:：]?', sidebar_region)
        if len(label_boxes) == 1:
            label_cy = (label_boxes[0].y + label_boxes[0].height / 2) / self.height
            row_region = (0.0, max(0.0, label_cy - 0.035), 0.22, min(1.0, label_cy + 0.035))
            ratio_boxes = self._weekly_find(boxes, r'\d+/\d+', row_region)
            if len(ratio_boxes) == 1:
                done, total = (int(part) for part in clean(ratio_boxes[0].name).split('/'))
                if total > 0 and done >= total:
                    return True
        return False

    def _weekly_peak_popup(self, boxes):
        if self._weekly_on_orders_page(boxes):
            return False
        # Maa's PC override changes the title ROI to [561,116,161,55]; keep a
        # generous top-center window while excluding the bottom-left entry button.
        return self._weekly_one(boxes, fixed_pattern('周期报酬'), (.30, .08, .70, .30)) is not None

    def _weekly_entry(self, label, deadline, attempts):
        """Enter target mode via 委托 -> 周期订单 (or confirm already done there)."""
        self._weekly_entry_done = None
        remaining = deadline - time.monotonic()
        if remaining < .1:
            return None
        self.ensure_main(time_out=remaining)
        self.info_set('current_task', label)
        done_steady = 0
        card_title_expected = '常规挑战' if label == '首领挑战' else label
        for _ in range(self.weekly_max_frames):
            boxes = self._weekly_read(deadline)
            if boxes is None:
                break
            blocked = self._weekly_obstacle(boxes, deadline, attempts)
            if blocked is None:
                break
            if blocked:
                done_steady = 0
                continue
            if self._weekly_dialog(boxes):
                done_steady = 0
                self.sleep(.5)
                continue
            on_orders = self._weekly_on_orders_page(boxes)
            if not on_orders:
                done_steady = 0
                if label == '峰值推定' and (
                    self._weekly_peak_popup(boxes)
                    or self._weekly_find(boxes, fixed_pattern('常规峰值', '极限峰值', '新周期开启', '新周期开'))
                    or self._weekly_one(boxes, fixed_pattern('周期报酬'), (0, .60, .45, 1.0)) is not None
                ):
                    return boxes
                if label == '首领挑战' and self._weekly_find(boxes, fixed_pattern('常规挑战')):
                    return boxes
                commission = self._weekly_one(boxes, fixed_pattern('委托'), self.weekly_commission_entry_region)
                if commission is not None:
                    if not self._weekly_click(commission, '委托', attempts, deadline):
                        break
                self.sleep(.2)
                continue

            # On 委托 screen: ensure the 周期订单 tab is open.
            sidebar_modes = self._weekly_find(
                boxes, fixed_pattern('扩编实练', '首领挑战', '峰值推定', '逸趣导算'),
                self.weekly_orders_sidebar_region,
            )
            if not sidebar_modes:
                done_steady = 0
                tab = self._weekly_one(boxes, fixed_pattern('周期订单'), self.weekly_orders_tabs_region)
                if tab is not None:
                    if not self._weekly_click(tab, '周期订单', attempts, deadline):
                        break
                self.sleep(.2)
                continue

            # On 周期订单 tab: check whether the target mode card is already selected.
            card_selected = self._weekly_one(
                boxes, fixed_pattern(card_title_expected), self.weekly_orders_card_title_region,
            ) is not None
            if not card_selected:
                done_steady = 0
                sidebar_item = self._weekly_one(boxes, fixed_pattern(label), self.weekly_orders_sidebar_region)
                if sidebar_item is not None:
                    if not self._weekly_click(sidebar_item, '周期项_' + label, attempts, deadline):
                        break
                self.sleep(.2)
                continue

            # Target card is selected on the right panel.
            if label == '首领挑战' and self._weekly_orders_boss_done(boxes):
                done_steady += 1
                if done_steady >= 2:
                    self._weekly_entry_done = '周期订单显示挑战权限已用完（0），跳过'
                    return boxes
                self.sleep(.2)
                continue

            done_steady = 0
            # Restrict 前往 to the top card (y in [0.26, 0.44]) so 峰值推定
            # never clicks the lower 极限峰值 card's 前往 button (~y=0.69).
            go_button = self._weekly_one(boxes, fixed_pattern('前往'), self.weekly_orders_card_go_region)
            if go_button is not None:
                if not self._weekly_click(go_button, '前往_' + label, attempts, deadline):
                    break
            self.sleep(.2)
        return None

    def _weekly_permission(self, boxes):
        candidates = self._weekly_find(boxes, r'(?:消耗[:：]?)?(\d+)/1', (.68, .78, 1.0, .92))
        if len(candidates) != 1:
            return None
        match = re.fullmatch(r'(?:消耗[:：]?)?(\d+)/1', clean(candidates[0].name))
        if match is None:
            return None
        value = int(match.group(1))
        return value if 0 <= value <= 99 else None

    def _weekly_preparation(self, boxes):
        if self._weekly_dialog(boxes, allow_preparation=True):
            return None
        title = self._weekly_one(boxes, fixed_pattern('自律准备'), (.30, .15, .70, .32))
        # Boss preparation includes a reward-preview header above the slider, pushing
        # the label down to y~0.48 and rendering it inline as "自律作战次数：1".
        label = self._weekly_one(boxes, r'自律作战次数(?:[:：]?\d+)?', (.30, .30, .70, .54))
        confirm = self._weekly_one(boxes, fixed_pattern('确认'), (.50, .65, .80, .86))
        cancel = self._weekly_one(boxes, fixed_pattern('取消'), (.20, .65, .50, .86))
        if title is None or label is None or confirm is None or cancel is None:
            return None
        inline_count = re.search(r'自律作战次数[:：]?(\d+)', clean(label.name))
        if inline_count is not None:
            count = int(inline_count.group(1))
        else:
            count_box = self._weekly_one(boxes, r'\d+', (.43, .39, .57, .48))
            count = int(clean(count_box.name)) if count_box is not None else None
        cost_box = self._weekly_one(boxes, r'(?:消耗[:：]?)?\d+', (.40, .54, .62, .65))
        cost = int(re.search(r'\d+', clean(cost_box.name))[0]) if cost_box is not None else None
        return count, cost, confirm

    def _weekly_point_box(self, rel_x, rel_y, name):
        return Box(round(rel_x * self.width) - 2, round(rel_y * self.height) - 2, 4, 4, name=name)

    def _weekly_find_max_control(self, boxes):
        target = weekly_max_control(getattr(self, 'frame', None))
        if target is not None:
            return target
        # OCR fallback if the preparation dialog renders a readable MAX/ALL text label.
        return self._weekly_one(boxes, re.compile(r'^(?:MAX|ALL|最大)$', re.I), (.55, .36, .80, .52))

    def boss_fast(self):
        label = '首领挑战'
        deadline, attempts = time.monotonic() + self.weekly_timeout, {}
        self._weekly_consumption_pending = False
        boxes = self._weekly_entry(label, deadline, attempts)
        if boxes is None:
            return self._weekly_failed(label, '未进入首领挑战页面')
        if getattr(self, '_weekly_entry_done', None):
            return self._weekly_done(label, self._weekly_entry_done, deadline)
        available = None
        max_clicked = submitted = result_seen = result_closed = False
        steady = verified = 0
        for _ in range(self.weekly_max_frames):
            if boxes is None:
                break
            previous_steady, previous_verified = steady, verified
            steady = verified = 0
            blocked = self._weekly_obstacle(boxes, deadline, attempts)
            if blocked is None:
                break
            if not blocked:
                reward = self._weekly_find(boxes, fixed_pattern('获得道具', '获得奖励'))
                close = self._weekly_one(boxes, fixed_pattern('点击空白处关闭', '点击屏幕任意位置继续', '点击任意位置继续'), (0, .7, 1, 1))
                if submitted and (reward or (result_seen and close)) and not self._weekly_dialog(boxes):
                    result_seen = result_seen or bool(reward)
                    if close is not None:
                        if not self._weekly_click(close, '结果关闭', attempts, deadline):
                            break
                        result_closed = True
                elif reward or close:
                    # Unowned overlay is neither a confirmed sweep nor permission
                    # to click controls visible behind it.
                    steady = verified = 0
                elif (prepared := self._weekly_preparation(boxes)) is not None:
                    count, cost, confirm = prepared
                    steady = 0
                    if count is not None and cost is not None and count != cost:
                        verified = 0
                    elif (controls := sweep_controls(getattr(self, 'frame', None), with_position=True)) is not None:
                        # Primary path: use the same slider + A(ALL) geometric detector as
                        # ActivitySupplyMixin so multi-ticket sweeps (e.g. 3/1) reliably
                        # click MAX and confirm even when dialog digits/cost OCR drop out.
                        position, (all_x, all_y) = controls
                        if position == 'available':
                            verified = 0
                            if not submitted:
                                max_box = self._weekly_point_box(all_x, all_y, '最大次数')
                                if not self._weekly_click(max_box, '最大次数', attempts, deadline):
                                    break
                                max_clicked = True
                        elif position == 'max':
                            if available is not None and count is not None and count > available:
                                verified = 0
                            else:
                                verified = previous_verified + 1
                                if verified >= 2 and not submitted:
                                    self.sleep(.01)
                                    if time.monotonic() >= deadline:
                                        break
                                    submitted = self._weekly_consumption_pending = True
                                    if not self._weekly_click(confirm, '提交自律', attempts, deadline):
                                        break
                        else:
                            verified = 0
                    elif (available is None or count is None
                          or not 1 <= count <= available
                          or (cost is not None and cost != count)):
                        verified = 0
                    elif not max_clicked:
                        target = self._weekly_find_max_control(boxes)
                        if target is not None and self._weekly_click(target, '最大次数', attempts, deadline):
                            max_clicked = True
                    elif count == available and (cost is None or cost == count):
                        verified = previous_verified + 1
                        if verified >= 2 and not submitted:
                            # Submit once. A stale preparation screen can also
                            # be an unobserved network submission; never reopen.
                            self.sleep(.01)
                            if time.monotonic() >= deadline:
                                break
                            submitted = self._weekly_consumption_pending = True
                            if not self._weekly_click(confirm, '提交自律', attempts, deadline):
                                break
                    elif not submitted:
                        verified = 0
                        target = self._weekly_find_max_control(boxes)
                        if target is not None and not self._weekly_click(target, '最大次数', attempts, deadline):
                            break
                elif self._weekly_dialog(boxes):
                    steady = verified = 0
                else:
                    regular = self._weekly_one(boxes, fixed_pattern('常规挑战'))
                    sweep = self._weekly_one(boxes, fixed_pattern('自律'), (.5, .65, 1, 1))
                    permission = self._weekly_permission(boxes)
                    on_stage = regular is not None and sweep is not None
                    if on_stage and permission == 0 and (not submitted or (result_seen and result_closed)):
                        steady = previous_steady + 1
                        if steady >= 2:
                            self._weekly_consumption_pending = False
                            return self._weekly_done(label, '已使用挑战权限并确认剩余0' if submitted else '挑战权限为0，跳过', deadline)
                    else:
                        steady = 0
                        if not submitted and on_stage and permission is not None and permission > 0:
                            available = permission
                            if not self._weekly_click(sweep, '自律入口', attempts, deadline):
                                break
                        elif not submitted and regular is not None and sweep is None:
                            if not self._weekly_click(regular, '常规挑战', attempts, deadline):
                                break
            self.sleep(.2)
            boxes = self._weekly_read(deadline)
        return self._weekly_failed(label, '自律已提交但结果未确认，不重复开战' if submitted else '首领自律页面或权限未确认')

    def peak_estimate_tion(self):
        """Claim weekly periodic rewards in 峰值推定 without entering 极限峰值 combat."""
        label = '峰值推定'
        deadline, attempts = time.monotonic() + self.weekly_timeout, {}
        boxes = self._weekly_entry(label, deadline, attempts)
        if boxes is None:
            return self._weekly_failed(label, '未进入峰值推定页面')
        if getattr(self, '_weekly_entry_done', None):
            return self._weekly_done(label, self._weekly_entry_done, deadline)
        empty_frames = 0
        claim_sent = reward_seen = reward_closed = False
        for _ in range(self.weekly_max_frames):
            if boxes is None:
                break
            blocked = self._weekly_obstacle(boxes, deadline, attempts)
            if blocked is None:
                break
            if blocked:
                empty_frames = 0
            else:
                reward = self._weekly_find(boxes, fixed_pattern('获得道具', '获得奖励'))
                close = self._weekly_one(boxes, fixed_pattern('点击空白处关闭', '点击屏幕任意位置继续', '点击任意位置继续'), (0, .7, 1, 1))
                if reward or close:
                    empty_frames = 0
                    if reward and claim_sent and not self._weekly_dialog(boxes):
                        reward_seen = True
                    if close is not None and not self._weekly_dialog(boxes):
                        if not self._weekly_click(close, '奖励关闭', attempts, deadline):
                            break
                        reward_closed = reward_seen
                elif self._weekly_dialog(boxes):
                    empty_frames = 0
                elif self._weekly_peak_popup(boxes):
                    # Always prefer the bottom-right 一键领取 button over individual
                    # row 领取 buttons (row 3's 领取 at y~0.70 overlaps the bottom band).
                    bulk_claims = self._weekly_find(boxes, fixed_pattern('一键领取', '键领取'), (.30, .60, .98, .97))
                    if len(bulk_claims) > 1:
                        break
                    single_claims = (
                        [] if bulk_claims
                        else self._weekly_find(boxes, fixed_pattern('领取'), (.30, .35, .98, .97))
                    )
                    target = bulk_claims[0] if bulk_claims else (single_claims[0] if single_claims else None)
                    if target is not None:
                        empty_frames = 0
                        if not self._weekly_click(target, '领取周期报酬', attempts, deadline):
                            break
                        if reward_closed:
                            # A further available claim starts its own result
                            # check. An earlier reward cannot prove this claim.
                            reward_seen = reward_closed = False
                        claim_sent = True
                    else:
                        if claim_sent and reward_seen and reward_closed:
                            return self._weekly_done(label, '周期报酬已领取', deadline)
                        empty_frames += 1
                        if empty_frames >= 3 and not claim_sent:
                            return self._weekly_done(label, '周期报酬无可领取按钮', deadline)
                else:
                    # First weekly entry auto-opens the periodic-reward popup and
                    # often closes it right after the reward banner is dismissed.
                    # Once a claim produced and closed a reward banner, do not
                    # re-open the lower-left entry just to look for an empty modal.
                    if claim_sent and reward_seen and reward_closed:
                        return self._weekly_done(label, '周期报酬已领取', deadline)
                    empty_frames = 0
                    # The first-entry popup is optional. Explicitly open the
                    # lower-left reward entry on subsequent visits.
                    reward_entry = self._weekly_one(boxes, fixed_pattern('周期报酬'), (0, .60, .45, 1.0))
                    normal = self._weekly_one(boxes, fixed_pattern('常规峰值'), (.45, .45, 1.0, 1.0))
                    new_cycle = self._weekly_one(boxes, fixed_pattern('新周期开启', '新周期开'))
                    if new_cycle is not None:
                        if not self._weekly_click(new_cycle, '新周期', attempts, deadline):
                            break
                    elif reward_entry is not None:
                        if not self._weekly_click(reward_entry, '周期报酬入口', attempts, deadline):
                            break
                    elif normal is not None:
                        if not self._weekly_click(normal, '常规峰值', attempts, deadline):
                            break
            self.sleep(.2)
            boxes = self._weekly_read(deadline)
        return self._weekly_failed(label, '周期报酬领取结果未确认')
