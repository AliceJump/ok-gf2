"""PC activity navigation with a verified lounge start and bounded short steps.

References: MaaGF2Exilium's base/PC activity navigation pipelines, and local
2026-09-20 captures 054316.969975Z (map/lounge) and 060214.421096Z (tea prompt).
No Maa image assets are copied. This mixin stops at an interaction prompt;
it never presses F, selects food, or claims that today's food task is complete.
"""

import math
import re
import time

import cv2

from src.tasks.ActivityWorldRecognition import has_activity_world_icons
from src.tasks.FixedText import normalize_text


# Map positions establish context; OCR decoration need not match exactly.
_QUICK_TRAVEL_RE = re.compile(r"快捷前往")
_LOUNGE_RE = re.compile(r"休憩大厅")


class _ActivityNavigationFailed(Exception):
    pass


class ActivityNavigationMixin:
    @staticmethod
    def _activity_nav_text(box):
        return normalize_text(box.name)

    def _activity_nav_find(self, boxes, pattern, region=None):
        matches = []
        for box in boxes:
            if not pattern.search(self._activity_nav_text(box)):
                continue
            x = (box.x + box.width / 2) / self.width
            y = (box.y + box.height / 2) / self.height
            if region and not (region[0] <= x <= region[2] and region[1] <= y <= region[3]):
                continue
            matches.append(box)
        return matches

    def _activity_nav_is_world(self, boxes):
        # Observed PC HUD: Esc at top left, F1..F7 at top right. Menu and
        # confirmation text take precedence over any visible background HUD.
        blockers = re.compile(
            r"(?:确认|取消|购买|支付|充值|下一步|确认邀请|制作|经典饮品|当期特饮|今日已饮用|"
            r"获得道具|获得奖励|点击空白处关闭|点击屏幕任意位置继续|点击任意位置继续|"
            r"是否离开活动层.*|是否跳过.*|快捷前往|地图|形象管理|"
            r".*(?:公告|维护通知|更新说明|版本更新内容|退出游戏|返回登录|返回标题).*)"
        )
        if self._activity_nav_find(boxes, blockers):
            return False
        escape = self._activity_nav_find(boxes, re.compile(r"^esc$", re.I), (0, 0, 0.15, 0.16))
        keys = self._activity_nav_find(boxes, re.compile(r"^F[1-7]$", re.I), (0.55, 0, 1, 0.16))
        return ((bool(escape) and len({self._activity_nav_text(box).upper() for box in keys}) >= 3)
                or has_activity_world_icons(getattr(self, 'frame', None)))

    def _activity_nav_at_station(self, boxes, station):
        if not self._activity_nav_is_world(boxes):
            return False
        prompts = self._activity_nav_find(
            boxes, re.compile(re.escape(station) + r"(?:\d+/\d+)?"), (0.45, 0.25, 1, 0.8))
        other_station = '美味烹调' if station == '茶歇一刻' else '茶歇一刻'
        prompts = [box for box in prompts if other_station not in self._activity_nav_text(box)]
        keys = self._activity_nav_find(boxes, re.compile(r"^F$", re.I), (0.40, 0.25, 1, 0.8))
        for prompt in prompts:
            px = (prompt.x + prompt.width / 2) / self.width
            py = (prompt.y + prompt.height / 2) / self.height
            for key in keys:
                kx = (key.x + key.width / 2) / self.width
                ky = (key.y + key.height / 2) / self.height
                if 0 < px - kx <= 0.20 and abs(py - ky) <= 0.04:
                    return True
        # A full-frame pass can read the tea counter while missing its small F
        # glyph (2026-09-27 14:50 failure). Only a unique daily prompt
        # permits a second OCR pass, restricted to that prompt's nearby key.
        if len(prompts) != 1:
            return False
        expected = r'茶歇一刻[01]/1(?!\d)' if station == '茶歇一刻' else r'美味烹调'
        if station not in ('茶歇一刻', '美味烹调') or not re.search(
                expected, self._activity_nav_text(prompts[0])):
            return False
        return self._activity_nav_local_f(prompts[0])

    def _activity_nav_row_has_f(self, boxes, row, keys=None):
        """Return True when row has an adjacent F key in full-frame or local OCR."""
        if keys is None:
            keys = self._activity_nav_find(boxes, re.compile(r"^F$", re.I), (0.40, 0.25, 1, 0.8))
        rx = (row.x + row.width / 2) / self.width
        ry = (row.y + row.height / 2) / self.height
        for key in keys:
            kx = (key.x + key.width / 2) / self.width
            ky = (key.y + key.height / 2) / self.height
            if 0 < rx - kx <= 0.20 and abs(ry - ky) <= 0.04:
                return True
        return self._activity_nav_local_f(row)

    def _activity_nav_stacked_station(self, boxes, station):
        """Detect a valid station prompt sitting in an unselected multi-row F list.

        Example: an event/furniture item such as 「半夏衔雾」 occupies row 1 with [F],
        pushing 「美味烹调」 onto row 2 without an adjacent [F]. Single-row or already
        highlighted prompts return None so the original flow stays untouched.
        """
        if station not in ('茶歇一刻', '美味烹调'):
            return None
        if not self._activity_nav_is_world(boxes):
            return None
        prompts = self._activity_nav_find(
            boxes, re.compile(re.escape(station) + r"(?:\d+/\d+)?"), (0.45, 0.25, 1, 0.8))
        other_station = '美味烹调' if station == '茶歇一刻' else '茶歇一刻'
        prompts = [box for box in prompts if other_station not in self._activity_nav_text(box)]
        if len(prompts) != 1:
            return None
        prompt = prompts[0]
        prompt_text = self._activity_nav_text(prompt)
        expected = r'茶歇一刻[01]/1(?!\d)' if station == '茶歇一刻' else r'美味烹调'
        if not re.search(expected, prompt_text) or len(prompt_text) > 12:
            return None
        keys = self._activity_nav_find(boxes, re.compile(r"^F$", re.I), (0.40, 0.25, 1, 0.8))
        if self._activity_nav_row_has_f(boxes, prompt, keys=keys):
            return None
        prompt_left = prompt.x / self.width
        prompt_y = (prompt.y + prompt.height / 2) / self.height
        siblings = []
        for box in boxes:
            if box is prompt:
                continue
            text = self._activity_nav_text(box)
            if not text or re.fullmatch(r'F\d?', text, re.I):
                continue
            if len(re.findall(r'[\u4e00-\u9fffA-Za-z]', text)) < 2:
                continue
            box_left = box.x / self.width
            box_y = (box.y + box.height / 2) / self.height
            if not (0.45 <= box_left <= 0.90 and 0.25 <= box_y <= 0.80):
                continue
            if abs(box_left - prompt_left) > 0.04:
                continue
            dy = abs(box_y - prompt_y)
            if 0.04 < dy <= 0.24:
                siblings.append((dy, box))
        if not siblings:
            return None
        siblings.sort(key=lambda item: item[0])
        active_rows = [row for _, row in siblings[:4]
                       if self._activity_nav_row_has_f(boxes, row, keys=keys)]
        if len(active_rows) != 1:
            return None
        return prompt, active_rows[0]

    def _activity_nav_local_f(self, prompt):
        """Enlarge the key beside a verified prompt without capturing a new frame."""
        frame = getattr(self, 'frame', None)
        if (frame is None or frame.ndim != 3 or frame.shape[2] not in (3, 4)
                or frame.shape[:2] != (self.height, self.width)):
            return False
        py = (prompt.y + prompt.height / 2) / self.height
        text_left = prompt.x / self.width
        # PC interaction rows share a left-hand key followed by an icon and
        # label. The observed F lies .063 screen widths before the label, at
        # its vertical center. Relative bounds also work at scaled resolutions.
        left, right = max(.40, text_left - .084), min(1.0, text_left - .042)
        top, bottom = max(.25, py - .024), min(.80, py + .024)
        if left >= right or top >= bottom:
            return False
        x1, y1, x2, y2 = (round(left * self.width), round(top * self.height),
                          round(right * self.width), round(bottom * self.height))
        crop = frame[y1:y2, x1:x2]
        if crop.size == 0:
            return False
        # Normalize to ~204px height (equivalent to 4K x2) so PP-OCRv6 reliably detects single 'F' across 720p..4K.
        scale = max(2.0, 204.0 / max(1, crop.shape[0]))
        enlarged = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        local = self.ocr(frame=enlarged, match=re.compile(r'^F$', re.I)) or []
        keys = [key for key in local if re.fullmatch(r'F', self._activity_nav_text(key), re.I)
                and 0 <= key.x < key.x + key.width <= enlarged.shape[1]
                and 0 <= key.y < key.y + key.height <= enlarged.shape[0]]
        return len(keys) == 1

    def _activity_nav_is_map(self, boxes):
        if self._activity_nav_find(boxes, re.compile(
                r"确认|取消|购买|支付|充值|获得道具|获得奖励|点击空白处关闭|点击屏幕任意位置继续|点击任意位置继续|是否.*|"
                r".*(?:公告|维护通知|更新说明|版本更新内容|退出游戏|返回登录|返回标题).*")):
            return False
        if self._activity_nav_find(boxes, re.compile(r"(?:[／/]*地图)"), (0, 0, 0.30, 0.30)):
            return True
        # The saved PC OCR omits the left "地图" title but reads the right
        # panel as "🎯快捷前往", "休憩大厅▼", "娱乐室", "光影露台".
        heading = self._activity_nav_find(boxes, _QUICK_TRAVEL_RE, (0.70, 0, 1, 0.20))
        rooms = self._activity_nav_find(
            boxes, re.compile(r"休憩大厅▼?|娱乐室|光影露台"), (0.70, 0.08, 0.93, 0.98))
        if len(heading) == 1 and len({self._activity_nav_text(box) for box in rooms}) >= 2:
            return True
        # 2026-09-26 collapsed map: its faint //地图 title is sometimes missed,
        # while the unique bottom-right yellow 快捷前往 button remains clear.
        quick = self._activity_nav_find(boxes, _QUICK_TRAVEL_RE, (0.75, 0.88, 1, 1))
        frame = getattr(self, 'frame', None)
        if len(quick) != 1 or frame is None or frame.ndim != 3:
            return False
        h, w = frame.shape[:2]
        region = frame[round(h * .92):round(h * .962), round(w * .817):round(w * .973), :3]
        if region.size == 0:
            return False
        yellow = cv2.inRange(cv2.cvtColor(region, cv2.COLOR_BGR2HSV), (18, 100, 130), (40, 255, 255))
        return float((yellow > 0).mean()) >= .35

    def _activity_nav_lounge_row(self, boxes):
        if not self._activity_nav_is_map(boxes):
            return None
        headings = self._activity_nav_find(
            boxes, _QUICK_TRAVEL_RE, (0.70, 0, 1, 0.20))
        rows = self._activity_nav_find(
            boxes, _LOUNGE_RE, (0.70, 0.08, 0.93, 0.90))
        return rows[0] if len(headings) == 1 and len(rows) == 1 else None

    def _activity_nav_teleport_button(self, row):
        # The observed quick-travel row ends in a yellow square arrow button.
        # Detect that unique visible control, rather than blindly clicking its
        # previous pixel coordinate or assuming every yellow icon is travel.
        frame = self.frame
        if frame is None or frame.ndim != 3 or frame.shape[:2] != (self.height, self.width):
            raise _ActivityNavigationFailed("地图截图尺寸与当前客户区不一致")
        center_y = row.y + row.height / 2
        left, right = int(self.width * 0.93), int(self.width * 0.995)
        top = max(0, int(center_y - self.height * 0.04))
        bottom = min(self.height, int(center_y + self.height * 0.04))
        mask = cv2.inRange(frame[top:bottom, left:right, :3], (0, 180, 180), (120, 255, 255))
        _, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
        candidates = []
        for x, y, width, height, area in stats[1:]:
            if (self.width * 0.008 <= width <= self.width * 0.04
                    and self.height * 0.015 <= height <= self.height * 0.08
                    and 0.65 <= width / height <= 1.5
                    and area / (width * height) >= 0.45):
                candidates.append(((left + x + width / 2) / self.width,
                                   (top + y + height / 2) / self.height))
        if len(candidates) != 1:
            raise _ActivityNavigationFailed("休憩大厅所在行没有唯一可确认的传送按钮")
        return candidates[0]

    def _activity_nav_steps(self, station):
        # These remain the original user-calibrated routes. Splitting a hold
        # adds observation points; it does not invent extra search directions.
        if station == "茶歇一刻":
            value = self.config.get("喝水", "1.087-1.4-0.5")
            if not isinstance(value, str) or len(value.split("-")) != 3:
                raise _ActivityNavigationFailed("喝水配置必须是三段按键时长")
            values = value.split("-")
            keys = ("a", "w", "d")
        else:
            values = (self.config.get("吃饭", "1.0"), 0)
            keys = ("s", "d")
        steps = []
        for key, value in zip(keys, values):
            try:
                duration = float(value) if not isinstance(value, bool) else math.nan
            except (TypeError, ValueError):
                raise _ActivityNavigationFailed("活动层按键时长必须为有效数字") from None
            if not math.isfinite(duration) or duration < 0:
                raise _ActivityNavigationFailed("活动层按键时长必须为有限非负数")
            # The old zero-duration option emits a short tap, rather than
            # omitting that direction entirely.
            duration = duration or 0.04
            chunks = math.ceil(duration / 0.3)
            if chunks + len(steps) > 16:
                raise _ActivityNavigationFailed("配置路线超过导航的16步上限")
            for index in range(chunks):
                steps.append((key, min(0.3, duration - index * 0.3)))
        return steps

    def navigate_activity_station(self, station):
        """Return True only at a verified station + F prompt; never consume food.

        The complete operation has a 20-second deadline, and at most 16 walking
        inputs. An unknown page fails immediately. Task cancellation propagates.
        """
        if station not in ("茶歇一刻", "美味烹调"):
            raise ValueError("未知活动层导航目标")
        deadline = time.monotonic() + 20

        def check_deadline():
            if time.monotonic() >= deadline:
                raise _ActivityNavigationFailed("导航超过20秒上限")

        def read_screen():
            check_deadline()
            self.next_frame()
            boxes = self.ocr() or []
            check_deadline()
            return boxes

        def arrived(boxes):
            if self._activity_nav_at_station(boxes, station):
                self.info_set("活动层导航", "已到达" + station + "交互位置")
                return True
            return False

        try:
            if self.is_adb():
                raise _ActivityNavigationFailed("此导航流程只支持PC活动层")
            boxes = read_screen()
            if arrived(boxes):
                return True
            if not self._activity_nav_is_world(boxes) and not self._activity_nav_is_map(boxes):
                raise _ActivityNavigationFailed("当前不是可确认的活动层或地图页面")
            steps = self._activity_nav_steps(station)
            if not self._activity_nav_is_map(boxes):
                check_deadline()
                self.send_key("m", after_sleep=0.5)
                boxes = read_screen()
            if not self._activity_nav_is_map(boxes):
                raise _ActivityNavigationFailed("未确认活动层地图，停止导航")
            row = self._activity_nav_lounge_row(boxes)
            if row is None:
                quick = self._activity_nav_find(boxes, _QUICK_TRAVEL_RE)
                if len(quick) != 1:
                    raise _ActivityNavigationFailed("无法确认快捷前往入口")
                check_deadline()
                self.click(quick[0], after_sleep=0.4)
                boxes = read_screen()
                row = self._activity_nav_lounge_row(boxes)
            if row is None:
                raise _ActivityNavigationFailed("无法唯一确认休憩大厅所在行")
            target = self._activity_nav_teleport_button(row)
            check_deadline()
            self.click(*target, after_sleep=0.6)
            boxes = read_screen()
            for _ in range(4):
                if not self._activity_nav_find(boxes, re.compile(r"移动中")):
                    break
                self.sleep(0.25)
                boxes = read_screen()
            lounge = self._activity_nav_find(boxes, re.compile(r"休憩大厅"), (0, 0.08, 0.30, 0.30))
            if not self._activity_nav_is_world(boxes) or len(lounge) != 1:
                raise _ActivityNavigationFailed("传送后未确认休憩大厅起点")
            if arrived(boxes):
                return True
            for key, duration in steps:
                # The previous fresh frame must still show the world HUD.
                # Menus, popups, or an unrecognized frame stop all movement.
                if not self._activity_nav_is_world(boxes):
                    raise _ActivityNavigationFailed("行走中页面发生变化，已停止移动")
                check_deadline()
                self.send_key(key, down_time=duration, after_sleep=0.15)
                boxes = read_screen()
                if arrived(boxes):
                    return True
            if not self._activity_nav_is_world(boxes):
                raise _ActivityNavigationFailed("行走后页面不明，已停止移动")
            raise _ActivityNavigationFailed("配置路线已走完，未确认目标交互提示")
        except _ActivityNavigationFailed as error:
            self.info_set("活动层导航", station + "未完成：" + str(error))
            self.log_error("活动层导航：" + str(error))
            self.screenshot("activity_navigation_failed")
            return False
