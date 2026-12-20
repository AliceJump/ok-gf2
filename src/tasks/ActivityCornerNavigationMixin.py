"""Fixed-camera PC food routes from a fresh or reentered activity-layer anchor.

Hold Alt with W/S continuously to the corner. After the minimum travel, compare fresh
scenery while the key stays down; release only after stable observations, then
check the interaction after each short correction.
"""

import re
import time

import cv2
import numpy as np

from src.tasks.ActivityNavigationMixin import ActivityNavigationMixin, _ActivityNavigationFailed
from src.tasks.ActivityContinuousInputMixin import ActivityContinuousInputMixin


class ActivityCornerNavigationMixin(ActivityContinuousInputMixin, ActivityNavigationMixin):
    corner_timeout = 90
    corner_travel_seconds = {'茶歇一刻': 10.0, '美味烹调': 4.0}
    corner_max_travel_seconds = {'茶歇一刻': 40.0, '美味烹调': 25.0}
    corner_similarity_threshold = 0.90
    corner_stable_pairs = 2
    corner_sample_interval = 1.0
    corner_nudge_seconds = 0.15

    def _activity_nav_is_world(self, boxes):
        # B/F2 panels can leave the world HUD visible behind them.
        if self._activity_nav_find(boxes, re.compile(
                r'.*(?:菜品档案|用餐效果|饮用效果|饮品加成|种植奖励|栽培|逸趣事件|常规菜品|移动中|加载中).*')):
            return False
        return super()._activity_nav_is_world(boxes)

    @staticmethod
    def _corner_frame_valid(frame):
        if (not isinstance(frame, np.ndarray) or frame.dtype != np.uint8 or frame.ndim != 3
                or frame.shape[2] < 3 or frame.shape[0] < 360 or frame.shape[1] < 640):
            return False
        gray = cv2.resize(cv2.cvtColor(frame[:, :, :3], cv2.COLOR_BGR2GRAY), (320, 180))
        return float(gray.std()) >= 3 and int(np.ptp(gray)) >= 25

    @staticmethod
    def _corner_similarity(previous, current):
        """Compare the right-hand scenery, ignoring the left aquarium and NPCs.

        The user-selected threshold is 90%, after the minimum continuous hold.
        Top HUD and the bottom edge do not participate in the comparison.
        """
        if (not ActivityCornerNavigationMixin._corner_frame_valid(previous)
                or not ActivityCornerNavigationMixin._corner_frame_valid(current)
                or previous.shape != current.shape):
            return None
        scenes = []
        for frame in (previous, current):
            gray = cv2.GaussianBlur(cv2.resize(cv2.cvtColor(frame[:, :, :3], cv2.COLOR_BGR2GRAY),
                                             (320, 180)), (3, 3), 0).astype(np.float32)
            scene = gray[round(.16 * 180):round(.90 * 180), 160:320]
            if float(scene.std()) < 6 or float(cv2.Laplacian(scene, cv2.CV_32F).var()) < 20:
                return None
            scenes.append(scene)
        return float(cv2.matchTemplate(scenes[0], scenes[1], cv2.TM_CCOEFF_NORMED)[0, 0])

    def _corner_key(self, key, duration):
        """Send a bounded key hold with the activity input cleanup contract."""
        if key not in ('m', 'w', 's', 'd') or not 0 < duration <= 0.5:
            raise ValueError('活动区导航按键或时长超出允许范围')
        with self._corner_hold_key(key) as hold:
            hold.wait(duration)

    def navigate_activity_station(self, station, *, from_entry=False):
        if station not in ('茶歇一刻', '美味烹调'):
            raise ValueError('未知活动层导航目标')
        # Stop on the first verified prompt; three taps is a ceiling, not a
        # fixed sequence. The PC route was reconfirmed by the user on 09-28.
        direction, correction, max_taps = ('w', 'd', 3) if station == '茶歇一刻' else ('s', 'w', 3)
        deadline = time.monotonic() + self.corner_timeout
        force_reentry = bool(getattr(self, '_activity_route_requires_reentry', False))
        # An interrupted/failed route must not reuse its old position on the
        # next module retry, even if the last interaction label lingers.
        self._activity_route_requires_reentry = True
        self._activity_nav_last_arrived_stacked = None
        self.info_set('活动层导航', '休憩大厅定位：' + station)

        def check_deadline():
            if time.monotonic() >= deadline:
                raise _ActivityNavigationFailed('靠墙导航超过总时限')

        def read_screen(*, allow_loading=False, held=None):
            if held is None:
                self.sleep(0.01)
            else:
                held.checkpoint()
            check_deadline()
            self.next_frame()
            if not self._corner_frame_valid(self.frame):
                if allow_loading:
                    return []
                raise _ActivityNavigationFailed('截图无效或近乎纯色，不采用当前OCR结果')
            boxes = self.ocr() or []
            if held is not None:
                held.checkpoint()
            check_deadline()
            return boxes

        def arrived(boxes):
            if self._activity_nav_at_station(boxes, station):
                self._activity_route_requires_reentry = False
                self._activity_nav_last_arrived_stacked = None
                self.info_set('活动层导航', '已到达' + station + '交互位置')
                self.screenshot('corner_navigation_arrived')
                return True
            if self._activity_nav_stacked_station(boxes, station) is not None:
                self._activity_route_requires_reentry = False
                self._activity_nav_last_arrived_stacked = station
                self.info_set('活动层导航', '已到达' + station + '交互位置（多行交互列表）')
                self.screenshot('corner_navigation_arrived')
                return True
            return False

        def require_world(boxes):
            if not self._activity_nav_is_world(boxes):
                raise _ActivityNavigationFailed('未确认活动世界，停止移动')

        def hold_until_wall():
            minimum = self.corner_travel_seconds[station]
            hold_deadline = min(deadline, time.monotonic() + self.corner_max_travel_seconds[station])
            self.info_set('靠墙定位', f'{direction.upper()} 持续按住，{minimum:g}s 后检测是否停稳')
            with self._corner_hold_key(direction, deadline=hold_deadline) as held:
                held.wait(min(minimum, max(0, hold_deadline - time.monotonic())))
                boxes = read_screen(held=held)
                require_world(boxes)
                previous = self.frame.copy()
                stable = 0
                while time.monotonic() < hold_deadline:
                    remaining = hold_deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    held.wait(min(self.corner_sample_interval, remaining))
                    boxes = read_screen(held=held)
                    require_world(boxes)
                    if time.monotonic() >= hold_deadline:
                        break
                    similarity = self._corner_similarity(previous, self.frame)
                    previous = self.frame.copy()
                    stable = stable + 1 if (similarity is not None
                                            and similarity > self.corner_similarity_threshold) else 0
                    self.info_set('靠墙画面检测', '画面细节不足，继续按住' if similarity is None else
                                  f'右半画面相似度 {similarity:.1%}，'
                                  f'连续稳定 {stable}/{self.corner_stable_pairs}')
                    if stable >= self.corner_stable_pairs:
                        return boxes
                raise _ActivityNavigationFailed('持续按住后仍未确认画面停稳，未开始微调或交互')

        try:
            if self.is_adb():
                raise _ActivityNavigationFailed('靠墙导航只支持PC活动区')
            boxes = read_screen()
            if not force_reentry and arrived(boxes):
                return True
            # A slow frame rate can leave the first route short. Retry only
            # after all nudges end on a verified world screen, and reset the
            # entry/camera anchor before another continuous hold.
            # Both rounds share the original deadline.
            for attempt in range(2):
                check_deadline()
                if attempt == 0 and from_entry and not force_reentry and self._activity_nav_is_world(boxes):
                    # The task has just entered from home without moving or
                    # touching the camera. Consume that one-use anchor directly;
                    # an old location label on an arbitrary existing screen cannot grant it.
                    self.info_set('活动层导航', '活动区默认入口直接靠墙：' + station)
                else:
                    # Returning through navigation resets both position and
                    # camera. Do not open M, quick travel, or scroll a map list.
                    self.info_set('活动层导航', '返回导航后重新进入活动层：' + station)
                    remaining = deadline - time.monotonic()
                    if self.ensure_main(time_out=min(30, remaining)) is False:
                        raise _ActivityNavigationFailed('未确认返回导航页，不能重置起点')
                    check_deadline()
                    self._activity_recovery_touched = False
                    self._activity_world_recovery_used_input = False
                    if not self.wait_click_ocr(match='活动层', box=self.box.right,
                                               time_out=min(3, deadline - time.monotonic()),
                                               raise_if_not_found=False):
                        raise _ActivityNavigationFailed('未确认活动层入口')
                    self._home_activity_context = True
                    check_deadline()
                    if not self.is_free_layer(time_out=min(20, deadline - time.monotonic())):
                        raise _ActivityNavigationFailed('重进后未确认活动世界')
                    check_deadline()
                    if not self.return_to_activity_world():
                        raise _ActivityNavigationFailed('重进后未恢复活动世界')
                    check_deadline()
                    ready = 0
                    for _ in range(30):
                        boxes = read_screen(allow_loading=True)
                        ready = ready + 1 if self._activity_nav_is_world(boxes) else 0
                        if ready >= 2:
                            break
                        self.sleep(0.3)
                    if ready < 2:
                        raise _ActivityNavigationFailed('重进后未连续确认默认起点')
                if arrived(boxes):
                    return True
                require_world(boxes)
                self.screenshot('corner_navigation_entry')
                boxes = hold_until_wall()
                self.sleep(0.25)
                boxes = read_screen()
                if arrived(boxes):
                    return True
                require_world(boxes)
                self.screenshot('corner_navigation_wall')
                for tap in range(max_taps):
                    require_world(boxes)
                    check_deadline()
                    self.info_set('导航微调', f'{correction.upper()} 第{tap + 1}次')
                    self._corner_key(correction, self.corner_nudge_seconds)
                    # The interaction label can animate in after movement.
                    # Observe several fresh frames before issuing another tap.
                    for _ in range(3):
                        self.sleep(0.25)
                        boxes = read_screen()
                        if arrived(boxes):
                            return True
                        require_world(boxes)
                require_world(boxes)
                if attempt == 0:
                    self.info_set('活动层导航', '停稳后仍未见目标F提示，返回导航重进活动层重试一次')
            raise _ActivityNavigationFailed('两轮靠墙与短按微调后仍未确认目标F交互提示')
        except _ActivityNavigationFailed as error:
            self.info_set('活动层导航', station + '未完成：' + str(error))
            self.log_error('活动层导航：' + str(error))
            self.screenshot('corner_navigation_failed')
            return False
