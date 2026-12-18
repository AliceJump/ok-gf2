from time import perf_counter, sleep

import win32con
from ok import Box
from ok.device.interaction_methods.genshin import GenshinInteraction

from src.core.BaseGfTask import BaseGfTask, map_re
from src.data.FeatureList import FeatureList as fL
from src.tasks.map_cards import State, read_cards, same_view
from src.tasks.map_progress import MapProgress, VisitResult
from src.tasks.map_recognition import MapRecognizer, stable_map_names


class ClearMapTask(BaseGfTask):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "推图"
        self.description = "从要推的图的最左边开始"
        self._map_recognizer = MapRecognizer()

    def find_map_names(self, frame, recheck=False):
        boxes = self._map_recognizer.recognize(frame)
        if recheck:
            boxes = self._map_recognizer.recognize_regions(frame, boxes)
        self.draw_boxes("map_names", boxes, color="green")
        return boxes

    def _map_icons(self, frame):
        """原版两个图标均在 OCR 的同一帧中检索。指引箭头下方才是关卡。"""
        h, w = frame.shape[:2]
        area = Box(0, h * 100 / 1080, w, h * 880 / 1080)
        icons = self.find_feature(feature_name=fL.not_clear_one, box=area, frame=frame)
        arrows = self.find_feature(feature_name=fL.now_icon, box=area, frame=frame, limit=1)
        return icons + [b.copy(y_offset=round((0.489 - 0.380) * h)) for b in arrows]

    def _detail_visible(self, frame):
        """详情展开时仍能读到背后的关卡。用同帧右下按钮和上方栏目交叉确认。"""
        buttons = self.ocr(frame=frame, x=0.68, y=0.8, match=["观看", "挑战"]) or []
        if len(buttons) != 1:
            return False
        panel = self.ocr(frame=frame, x=0.68, to_y=0.8) or []
        return any("特殊奖励" in (b.name or "") or "推荐等级" in (b.name or "") for b in panel)

    def _wait_cards(self, recheck=False):
        """稳定的空结果只触发复查。无画面或一直在移动则不操作。"""
        self._map_recognizer.prepare()
        previous = None
        closed_detail = False
        start = perf_counter()

        def stable():
            nonlocal previous, closed_detail
            frame = self.frame
            if frame is None or not frame.size:
                previous = None
                self.sleep(0.15)
                return None
            current = self.find_map_names(frame, recheck)
            if previous is not None and stable_map_names(previous, current, 8 * self.width / 1920):
                icons = self._map_icons(frame)
                if (current or icons) and self._detail_visible(frame):
                    # 无法确认面板属于哪个目标，只返回一次，丢弃被遮挡的坐标。
                    if closed_detail:
                        raise RuntimeError("推图未完成，返回后关卡详情仍未关闭")
                    self.log_info("检测到已展开的关卡详情，返回地图重新定位")
                    self.back(after_sleep=0.5)
                    closed_detail = True
                    previous = None
                    return None
                cards = read_cards(frame, current, icons)
                sample = frame[::32, ::32, :3]
                if cards or sample.max() != sample.min():
                    return (cards,)
            previous = current
            self.sleep(0.15)
            return None

        result = self.wait_until(stable, time_out=15)
        cards = result[0] if result else None
        summary = "，".join(f"{c.label} {c.reason or c.state}" for c in cards or [])
        phase = "分区复查" if recheck else "地图识别"
        empty = "画面缺失或不稳定" if cards is None else "没有找到关卡"
        self.log_info(f"{phase} {perf_counter() - start:.2f}s，{summary or empty}")
        return cards

    def find_boxes(self, boxes, match=None, boundary=None):
        """战斗、剧情回图恢复原版地图 OCR，保留原有弹窗和继续前进处理。"""
        # 补充窗口也有“确认”。在通用流程处理按钮前停止，不动用游戏资源。
        if any("情报拼图补充" in (b.name or "").replace(" ", "") for b in boxes or ()):
            raise RuntimeError("推图未完成，体力不足，出现情报拼图补充窗口，未自动补充")
        patterns = match if isinstance(match, list) else [match]
        if not any(pattern is map_re for pattern in patterns):
            return super().find_boxes(boxes, match=match, boundary=boundary)
        other_patterns = [pattern for pattern in patterns if pattern is not map_re]
        result = super().find_boxes(boxes, match=other_patterns, boundary=boundary) if other_patterns else []
        if result:
            return result
        return super().find_boxes(self.find_map_names(self.frame), boundary=boundary)

    def skip_dialogs(self, end_match, *args, **kwargs):
        # 仅接管 auto_battle 点击“作战开始”后检查部署提示的那一段。
        if not isinstance(end_match, list) or not any(
            getattr(rule, "pattern", rule) == "还有可部署" for rule in end_match
        ):
            return super().skip_dialogs(end_match, *args, **kwargs)

        for retry in range(2):
            result = super().skip_dialogs([*end_match, "作战开始"], *args, **kwargs)
            if not result:
                return result
            if normal := [b for b in result if b.name != "作战开始"]:
                return normal
            # 原流程返回前已等待一秒。重新取帧，避免对转场残影或弹窗重复点击。
            boxes = self.ocr() or []
            if normal := self.find_boxes(boxes, match=end_match):
                return normal
            start = self.find_boxes(boxes, match="作战开始", boundary=self.box.bottom)
            if (
                len(start) != 1
                or not self.find_boxes(boxes, match=["部署人形", "部署支援"])
                or self.find_boxes(boxes, match=["确认", "取消"])
            ):
                return super().skip_dialogs(end_match, *args, **kwargs)
            if retry:
                raise RuntimeError("推图未完成，重试作战开始后仍停留在部署界面，请检查编队")
            self.log_info("仍在部署界面，重新定位并点击作战开始，重试 1 次")
            self.click_box(start[0], after_sleep=1)

    def _enter(self, card, verify_only=False) -> VisitResult:
        """详情有特殊奖励才允许发起。回图复核时只读详情，不重复战斗或观看。"""
        start = perf_counter()
        self.click(Box(card.x, card.y, card.w, card.h, name=card.label), after_sleep=0.45)
        keywords = ["特殊奖励", "观看", "挑战"]
        detail = self.wait_ocr(box="right", match=keywords, time_out=4) or []
        buttons = self.find_boxes(detail, match=["观看", "挑战"])
        reward = self.find_boxes(detail, match="特殊奖励")
        # 详情展开时按钮和奖励可能先后出现。无奖励需再读一帧相同按钮。
        previous = None
        if detail and (not reward or not buttons):
            if len(buttons) == 1 and not reward:
                previous = buttons[0].name
            self.sleep(0.35)
            fresh = self.wait_ocr(box="right", match=keywords, time_out=1) or []
            buttons = self.find_boxes(fresh, match=["观看", "挑战"])
            reward = self.find_boxes(fresh, match="特殊奖励")
        self.log_info(f"{card.label} 等待详情 {perf_counter() - start:.2f}s")
        if not reward or len(buttons) != 1 or verify_only:
            if detail:
                self.back(after_sleep=0.5)
            if not reward and len(buttons) == 1 and buttons[0].name == previous:
                self.log_info(f"{card.label} 详情无特殊奖励，跳过")
                return VisitResult.NO_REWARD
            self.log_warning(f"{card.label} 详情未能确认，返回地图复查")
            return VisitResult.UNCERTAIN
        action = buttons[0]
        start = perf_counter()
        self.click(action, after_sleep=1)
        if action.name == "挑战":
            self.auto_battle(end_match=map_re, has_dialog=True)
        else:
            self.skip_dialogs(end_match=map_re)
        self.log_info(f"{card.label} {action.name}流程返回 {perf_counter() - start:.2f}s，等待回图确认")
        return VisitResult.STARTED

    @staticmethod
    def _drag_post_message(driver, x1, x2, row):
        """在一次窗口激活内同步系统光标与左键移动消息，中断时也要松开。"""
        steps = 24

        def drag():
            x = x1
            driver.do_mouse_down(x, row)
            try:
                sleep(0.08)
                for i in range(1, steps + 1):
                    x = round(x1 + (x2 - x1) * i / steps)
                    driver.make_mouse_position(x, row)
                    driver.move(x, row, down_btn=win32con.MK_LBUTTON)
                    sleep(0.015)
                sleep(0.12)
            finally:
                driver.do_mouse_up(x, row)
            return True

        if not driver.operate(drag):
            raise RuntimeError("推图未完成，地图拖动输入失败")

    def _move_map(self, cards, direction, retry):
        """在空白区域拖动，保留相邻视野的重叠部分。重试时改用另一条空白带。"""
        lanes = [
            y
            for y in (0.76, 0.24, 0.68, 0.32, 0.54, 0.42)
            if all(abs(c.center[1] - y * self.height) > 0.07 * self.height for c in cards)
        ]
        if not lanes:
            return False
        y = lanes[min(retry, len(lanes) - 1)]
        offset = 0.17 * direction
        driver = self.executor.interaction
        windows = isinstance(driver, GenshinInteraction)
        if windows and not getattr(driver, "session_mouse_enabled", lambda: False)():
            # v1.3.5 的 PostMessage 滑动按实际时长插值，但中途只发移动消息。
            x1, x2 = int((0.5 + offset) * self.width), int((0.5 - offset) * self.width)
            self.executor.reset_scene()
            self._drag_post_message(driver, x1, x2, int(y * self.height))
        else:
            # 仅会话鼠标仍按每 100ms 一步换算，2.4 对应 24 步。
            self.swipe_relative(0.5 + offset, y, 0.5 - offset, y, duration=2.4 if windows else 0.45, settle_time=0.15)
        self.sleep(0.35)
        return True

    def _visit(self, progress, target):
        """只在发起挑战或观看时返回需要回图确认的关卡。"""
        key = progress.key(target)
        verify_only = key in progress.started
        if verify_only:
            self.log_info(f"复核 {target.label} 的特殊奖励")
        else:
            self.log_info(f"选关 {target.label}，重试 {progress.attempts[key]} 次")
        outcome = self._enter(target, verify_only=verify_only)
        progress.record(key, outcome)
        if outcome == VisitResult.STARTED:
            return key, target.label
        return None

    def run(self):
        progress = MapProgress()
        direction = 1
        previous_drag = None
        stationary = uncertain_moves = 0
        moved_right = moved_left = backtracked = check_left = False
        recheck = probed_empty = False
        returning = None
        tolerance = 8 * self.width / 1920
        for step in range(200):
            cards = self._wait_cards(recheck=recheck)
            if not cards:
                if not recheck:
                    self.log_info("未读到关卡，重新取帧并分区复查")
                    recheck = True
                    continue
                if cards is None or probed_empty:
                    raise progress.blocked("复查后仍无稳定的关卡位置")
                # 有效画面仍然没有编号或图标时，只探查一次。空屏不能证明到达边界。
                self.log_info("复查未找到关卡，移动视野再查一次")
                if not self._move_map([], direction, False):
                    raise progress.blocked("无法移动视野")
                probed_empty = check_left = True
                stationary = 0
                previous_drag = None
                continue

            probed_empty = False
            shift = progress.observe(
                cards, direction if previous_drag else 0, tolerance, returning=returning is not None
            )
            if previous_drag:
                if direction * shift > tolerance:
                    moved_right |= direction == 1
                    moved_left |= direction == -1
                    self.log_info(f"拖动后关卡横向位移 {-shift} 像素")
                    stationary = uncertain_moves = 0
                elif same_view(previous_drag, cards, tolerance):
                    stationary += 1
                    self.log_info(f"拖动后地图位置未变，连续 {stationary} 次")
                    uncertain_moves = 0
                else:
                    stationary = 0
                    uncertain_moves += 1
                previous_drag = None
            if (step == 0 or returning) and any(c.edge == "左" and c.state != State.PASSED for c in cards):
                check_left = True

            if returning:
                key, label = returning
                returning = None
                if key not in progress.passed:
                    self.log_info(f"{label} 回图后等待关卡更新，再定位一次")
                    self.sleep(0.5)
                    continue
                self.log_info(f"{label} 已确认首通，共 {progress.completed} 个")

            # 左移回查时也先处理可进入的关卡，再检查边界。
            if target := progress.target(cards, verify=recheck):
                stationary = uncertain_moves = 0
                recheck = False
                returning = self._visit(progress, target)
                continue

            if not recheck:
                self.log_info("当前目标均已检查或暂不可进入，重新取帧并分区复查")
                recheck = True
                continue
            if uncertain_moves >= 2:
                raise progress.blocked("连续两次无法确认拖动方向和卡片位移")
            if stationary >= 2:
                side = "右" if direction == 1 else "左"
                clipped = any(c.edge == side and (direction == 1 or c.state != State.PASSED) for c in cards)
                locked = any(c.state == State.LOCKED for c in cards)
                if clipped and not (direction == 1 and locked and not backtracked):
                    raise progress.blocked(f"{side}侧卡片仍被裁切，未确认边界")
                stationary = 0
                if direction == -1:
                    direction = 1
                    if moved_left:
                        check_left = False
                        self.log_info("已回查至左侧，重新向右检查前置关和支线")
                    else:
                        self.log_info("未观察到向左移动，重新向右复查")
                    continue
                if not locked and not progress.pending and not check_left and moved_right:
                    self.log_info(f"推图完成，已确认首通 {progress.completed} 个", notify=True)
                    return
                if backtracked:
                    if not moved_right:
                        raise progress.blocked("未观察到向右移动，无法确认地图右端")
                    raise progress.blocked("复扫后仍有遗漏或未确认的位置")
                backtracked = True
                direction = -1
                self.log_info("向左回查前置关和未确认项")
                continue

            retry = stationary + uncertain_moves
            self.log_info(f"向{'右' if direction == 1 else '左'}检查地图，重试 {retry} 次")
            if not self._move_map(cards, direction, retry):
                raise progress.blocked("未找到可拖动的空白区域")
            previous_drag = cards
        raise progress.blocked("超过单张地图的操作上限")
