"""PC F2 leisure rewards, verified against the 2026-09-20 client captures.

Read the settled daily page, retry visible claims, then close with Escape.
Repeated page observations distinguish no claim from an unfinished load.
"""

from functools import lru_cache
from pathlib import Path
import re
import time

import cv2

from src.tasks.ActivityWorldRecognition import has_activity_world_icons, has_dimmed_activity_world_icons
from src.tasks.LocalOcr import enlarged_region
from src.tasks.FixedText import fixed_pattern, normalize_text


@lru_cache(maxsize=1)
def _leisure_check_template():
    path = Path(__file__).resolve().parents[2] / 'assets/images/daily_status/leisure_claimed_check.png'
    return cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)


class ActivityRewardMixin:
    leisure_max_frames = 80
    leisure_timeout = 60
    leisure_action_limit = 4
    leisure_empty_frames = 5
    leisure_claim_region = (0.15, 0.73, 0.39, 0.89)
    # States containing 领取 are not claim controls. Decorative OCR text is.
    leisure_claim_pattern = fixed_pattern('一键领取', '键领取', '领取')
    leisure_blocking_pattern = (
        r'确认|取消|确定|购买|充值|支付|种植奖励|菜品档案|快捷前往|获得道具|获得奖励|'
        r'点击.*(?:关闭|继续)|'
        r'公告|维护通知|更新说明|版本更新内容|退出游戏|返回登录|返回标题|'
        r'售价|价格|￥|¥|\d+元|(?:是否|确认).*(?:购买|支付|消耗)')

    def _leisure_find(self, boxes, pattern, region=(0, 0, 1, 1)):
        found = []
        for box in boxes:
            x = (box.x + box.width / 2) / self.width
            y = (box.y + box.height / 2) / self.height
            if (region[0] <= x <= region[2] and region[1] <= y <= region[3]
                    and re.search(pattern, normalize_text(box.name))):
                found.append(box)
        return found

    def _leisure_is_world(self, boxes):
        food_world = getattr(self, '_food_is_world', None)
        if callable(food_world):
            return food_world(boxes)
        # F2 overlays keep the world hotkeys visible behind their dark scrim.
        # Any partial menu evidence takes precedence over the background HUD.
        if self._leisure_find(boxes, r'逸趣|导算|宜居|栽培|种植|菜品档案|快捷前往|'
                                    r'确认|取消|确定|获得|点击.*关闭|经典饮品|常规菜品|'
                                    r'今日已饮用|当前饮品|前往战役|是否离开|是否跳过|'
                                    r'公告|维护通知|更新说明|版本更新内容|退出游戏|返回登录|返回标题'):
            return False
        escape = self._leisure_find(boxes, r'^(?i:esc)$', (0, 0, 0.15, 0.16))
        keys = self._leisure_find(boxes, r'^(?i:F[1-7])$', (0.55, 0, 1, 0.16))
        frame = getattr(self, 'frame', None)
        if bool(escape) and len({box.name.upper() for box in keys}) >= 3:
            return not has_dimmed_activity_world_icons(frame)
        return has_activity_world_icons(frame)

    def _leisure_is_page(self, boxes):
        return bool(
            self._leisure_find(boxes, r'逸趣事件', (0.15, 0.14, 0.25, 0.22))
            and self._leisure_find(boxes, r'逸趣导算进度', (0.15, 0.22, 0.40, 0.36))
            and self._leisure_find(boxes, r'今日逸趣值', (0.40, 0.24, 0.60, 0.30)))

    def _leisure_observation(self, boxes):
        """Re-read a missed small claim on this verified page's current frame."""
        if (not self._leisure_is_page(boxes)
                or self._leisure_find(boxes, self.leisure_claim_pattern, self.leisure_claim_region)
                or self._leisure_find(boxes, self.leisure_blocking_pattern)):
            return boxes
        local = enlarged_region(self, self.leisure_claim_region)
        # Keep full-frame warnings even if the crop reads a clearer control.
        # Identical overlapping readings describe one control; spatially
        # distinct candidates remain ambiguous and may not authorize a click.
        result = list(boxes)
        for box in local:
            name = normalize_text(box.name)
            duplicate = False
            for existing in result:
                if name != normalize_text(existing.name):
                    continue
                overlap = (max(0, min(box.x + box.width, existing.x + existing.width)
                               - max(box.x, existing.x))
                           * max(0, min(box.y + box.height, existing.y + existing.height)
                                 - max(box.y, existing.y)))
                area = max(box.width * box.height, existing.width * existing.height)
                if area > 0 and overlap >= area * .8:
                    duplicate = True
                    break
            if not duplicate:
                result.append(box)
        return result

    @staticmethod
    def _leisure_has_check(frame, x, y):
        template = _leisure_check_template()
        if template is None or frame is None or frame.ndim != 3:
            return False
        height, width = frame.shape[:2]
        left, right = round((x - 20) * width / 1918), round((x + 20) * width / 1918)
        top, bottom = round((y - 20) * height / 1053), round((y + 20) * height / 1053)
        if left < 0 or top < 0 or right > width or bottom > height or right <= left or bottom <= top:
            return False
        crop = cv2.resize(frame[top:bottom, left:right, :3], (40, 40))
        mask = cv2.inRange(cv2.cvtColor(crop, cv2.COLOR_BGR2HSV), (40, 75, 110), (90, 255, 255))
        score = cv2.minMaxLoc(cv2.matchTemplate(mask, template, cv2.TM_CCOEFF_NORMED))[1]
        return score >= 0.70

    def _leisure_claimed_progress(self, boxes):
        """Return current progress only when every earned icon is checked."""
        if not self._leisure_is_page(boxes):
            return None
        progress = self._leisure_find(boxes, r'^\d+/400$', (0.32, 0.23, 0.40, 0.29))
        if len(progress) != 1:
            return None
        current = int(normalize_text(progress[0].name).split('/')[0])
        if not 0 <= current <= 400:
            return None
        # Fixed reward-card geometry from the actual 1918x1053 client frame.
        # The first two tiers have two icons; the final three have three.
        rows = ((80, 436, (611, 697)), (160, 533, (611, 697)),
                (240, 630, (525, 611, 697)), (320, 726, (525, 611, 697)),
                (400, 823, (525, 611, 697)))
        for milestone, y, columns in rows:
            if len(self._leisure_find(boxes, '^' + str(milestone) + '$',
                                     (0.16, y / 1053 - 0.024, 0.24, y / 1053 + 0.024))) != 1:
                return None
            if milestone <= current and not all(self._leisure_has_check(self.frame, x, y) for x in columns):
                return None
        return current

    def _leisure_visible_progress(self, boxes):
        """A populated daily page can have no claim, regardless of old checks."""
        if not self._leisure_is_page(boxes):
            return None
        progress = self._leisure_find(boxes, r'^\d+/400$', (0.32, 0.23, 0.40, 0.29))
        if len(progress) != 1:
            return None
        current = int(normalize_text(progress[0].name).split('/')[0])
        return current if 0 <= current <= 400 else None

    def _leisure_failed(self, reason):
        self.info_set('逸趣导算', '未完成：' + reason)
        self.log_error('逸趣导算：' + reason)
        self.screenshot('activity_leisure_failed')
        return False

    def collect_activity_leisure_rewards(self):
        """Open F2, select its event tab, claim if offered, and close it.

        Retry F2 only on stable world frames before any overlay appears.
        Re-observe after each input; clicks are not proof of a tab change or
        finished rewards. Retry dropped clicks within the same time budget.
        """
        self.info_set('current_task', 'activity_leisure_rewards')
        deadline = time.monotonic() + self.leisure_timeout
        f2_count = world_frames = close_count = settled_frames = 0
        tab_attempts = claim_attempts = 0
        last_f2_frame = -4
        overlay_seen = claimed = popup_closed = False
        previous_progress = None
        for attempt in range(self.leisure_max_frames):
            if time.monotonic() >= deadline:
                break
            self.next_frame()
            boxes = self.ocr() or []
            if time.monotonic() >= deadline:
                break
            boxes = self._leisure_observation(boxes)
            if time.monotonic() >= deadline:
                break
            recovery_popup = getattr(self, 'has_recovery_popup', None)
            if callable(recovery_popup) and recovery_popup(boxes):
                overlay_seen = True
                settled_frames = world_frames = 0
                self.sleep(.35)
                continue
            close = self._leisure_find(
                boxes, r'点击空白处关闭|点击屏幕任意位置继续|点击任意位置继续', (0.2, 0.80, 0.8, 0.97))
            reward = self._leisure_find(boxes, r'获得道具|获得奖励', (0.25, 0.04, 0.75, 0.23))
            if close or reward:
                overlay_seen = True
                settled_frames = world_frames = 0
                if claimed and len(close) == 1 and len(reward) == 1 and close_count < 3:
                    if time.monotonic() >= deadline:
                        break
                    self.click(close[0], after_sleep=0.4)
                    popup_closed = True
                    close_count += 1
                self.sleep(0.35)
                continue
            if self._leisure_find(boxes, self.leisure_blocking_pattern):
                overlay_seen = True
                settled_frames = world_frames = 0
                self.sleep(0.35)
                continue
            tab = self._leisure_find(boxes, r'逸趣事件', (0.15, 0.14, 0.25, 0.22))
            panel_check = getattr(self, '_food_has_panel', None)
            menu_visible = (panel_check(boxes) if callable(panel_check) else
                            bool(self._leisure_find(boxes, r'逸趣|导算|宜居|栽培')))
            if menu_visible:
                overlay_seen = True
                world_frames = 0
            if len(tab) == 1:
                if not self._leisure_is_page(boxes):
                    settled_frames = 0
                    previous_progress = None
                    sibling = self._leisure_find(boxes, r'宜居|栽培', (0.24, 0.14, 0.43, 0.22))
                    if sibling:
                        if tab_attempts >= self.leisure_action_limit:
                            return self._leisure_failed('逸趣事件页签点击4次仍未进入')
                        self.sleep(.01)
                        if time.monotonic() >= deadline:
                            break
                        self.click(tab[0], after_sleep=.4 if tab_attempts == 0 else 1.5)
                        tab_attempts += 1
                else:
                    # F2 remembers the last tab. A verified event page needs
                    # no redundant tab click, even after a reward popup.
                    claim = self._leisure_find(boxes, self.leisure_claim_pattern, self.leisure_claim_region)
                    if claim:
                        settled_frames = 0
                        previous_progress = None
                        if len(claim) == 1:
                            if claim_attempts >= self.leisure_action_limit:
                                return self._leisure_failed('逸趣一键领取点击4次后仍有领取按钮')
                            self.screenshot('activity_leisure_before_claim')
                            self.sleep(.01)
                            if time.monotonic() >= deadline:
                                break
                            self.click(claim[0], after_sleep=1.0 if claim_attempts == 0 else 1.5)
                            claim_attempts += 1
                            claimed = True
                            popup_closed = False
                            close_count = 0
                    else:
                        progress = self._leisure_visible_progress(boxes)
                        if progress is not None and (not claimed or popup_closed):
                            settled_frames = settled_frames + 1 if progress == previous_progress else 1
                            previous_progress = progress
                            if settled_frames >= self.leisure_empty_frames:
                                self.screenshot('activity_leisure_no_pending_rewards')
                                self.sleep(.01)
                                if time.monotonic() >= deadline:
                                    break
                                status = '奖励弹窗已关闭，未再发现领取按钮' if claimed else '当前页未显示领取按钮'
                                self.info_set('逸趣导算', status + f'（{progress}/400）')
                                self.back(after_sleep=0.4)
                                return True
                            # Controls can appear after a 1–2 second animation.
                            # Do not accept two transient buttonless frames.
                            self.sleep(.5)
                            continue
                        else:
                            settled_frames = 0
            elif not overlay_seen and self._leisure_is_world(boxes):
                world_frames += 1
                settled_frames = 0
                if f2_count < 3 and world_frames >= 2 and attempt - last_f2_frame >= 4:
                    if time.monotonic() >= deadline:
                        break
                    self.send_key('f2', after_sleep=0.4)
                    f2_count += 1
                    last_f2_frame = attempt
                    world_frames = 0
            else:
                settled_frames = world_frames = 0
            self.sleep(0.35)
        return self._leisure_failed('未确认稳定的每日页面或领取结果，停止重复操作')
