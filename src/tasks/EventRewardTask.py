"""按活动页面识别领奖证据。侧栏仅用于导航，红点、进度和奖励预览不能单独触发领取。"""

import re
from dataclasses import dataclass

import cv2
from ok import Box

from src.core.BaseGfTask import BaseGfTask, pop_ups
from src.tasks.daily.daily_activity_mixin import DailyActivityMixin

CLAIM = r"(?:可)?领取(?:奖励)?"
ALL = r"一键领取(?:奖励)?"


def cx(box):
    return box.x + box.width / 2


def cy(box):
    return box.y + box.height / 2


def find(boxes, pattern):
    matches = [b for b in boxes if re.fullmatch(pattern, re.sub(r"\s+", "", b.name))]
    return matches[0] if len(matches) == 1 else None


def blocked(boxes):
    """预览、消费和确认对话框即使识别到多个标记也必须拦截。"""
    return any(re.search(r"奖励预览|^(?:购买|取消|兑换|消耗)|(?:是否|确认)(?:购买|消耗|兑换)", b.name) for b in boxes)


def in_region(boxes, frame, x1, y1, x2, y2):
    h, w = frame.shape[:2]
    return [b for b in boxes if x1 * w < cx(b) < x2 * w and y1 * h < cy(b) < y2 * h]


def marker(frame, x, y, color):
    """在相对于文字行的局部区域查找状态标记。"""
    radius = round(frame.shape[0] * 0.023)
    area = frame[max(0, int(y) - radius) : int(y) + radius, max(0, int(x) - radius) : int(x) + radius]
    if not area.size:
        return False
    hsv = cv2.cvtColor(area, cv2.COLOR_BGR2HSV)
    low, high = (40, 98) if color == "green" else (0, 20)
    mask = cv2.inRange(hsv, (low, 95, 120 if color == "green" else 190), (high, 255, 255))
    return cv2.countNonZero(mask) > radius**2 * 0.1


@dataclass
class Rewards:
    status: str
    button: Box | None = None
    key: str = ""
    rows: tuple = ()


def echo(boxes, frame):
    if not find(in_region(boxes, frame, 0.26, 0.47, 0.57, 0.78), "回响计划"):
        return None
    days = in_region(boxes, frame, 0.565, 0.215, 0.63, 0.765)
    actions = in_region(boxes, frame, 0.77, 0.215, 0.88, 0.765)
    rows = []
    for day in days:
        if not re.fullmatch(r"\d{1,2}", day.name):
            continue
        action = find(
            [b for b in actions if abs(cy(b) - cy(day)) < 0.035 * frame.shape[0]],
            CLAIM + "|已领取|未达成|明日可领|未解锁",
        )
        if not action:
            continue
        rows.append((day.name, action.name, round(cy(day) / frame.shape[0] * 100)))
        if find([action], CLAIM):
            return Rewards(f"第{day.name}日可领取", action, day.name)
    if rows:
        return Rewards("，".join(f"{day}日{state}" for day, state, _ in rows), rows=tuple(rows))
    return None


def summon(boxes, frame):
    if not find(in_region(boxes, frame, 0, 0.05, 0.26, 0.16), "前线召集令"):
        return None
    score = find(in_region(boxes, frame, 0, 0.85, 0.12, 0.94), r"\d+")
    if not score or not find(boxes, "POINTS") or find(boxes, "奖励预览"):
        return None
    points = int(score.name)
    rows = []
    complete = []
    area = in_region(boxes, frame, 0.03, 0.16, 0.67, 0.77)
    for progress in area:
        value = re.fullmatch(r"(\d+)\s*/\s*(\d+)", progress.name)
        if not value or cx(progress) > 0.10 * frame.shape[1]:
            continue
        current, total = map(int, value.groups())
        nearby = [b for b in area if abs(cy(b) - cy(progress)) < 0.05 * frame.shape[0]]
        title = min((b for b in nearby if 0.10 * frame.shape[1] < cx(b) < 0.45 * frame.shape[1]), key=cy, default=None)
        if not title:
            continue
        rows.append((title.name, progress.name, round(cy(progress) / frame.shape[0] * 100)))
        button = find([b for b in nearby if cx(b) > 0.55 * frame.shape[1]], CLAIM)
        if current == total and total > 0 and not marker(frame, 0.608 * frame.shape[1], cy(progress), "green"):
            complete.append(title.name)
            if button:
                return Rewards(f"{points}分，{title.name}已完成", button, f"任务/{title.name}/{total}")
    batch = find(in_region(boxes, frame, 0.73, 0.81, 0.96, 0.93), ALL)
    if complete and batch:
        return Rewards(f"{points}分，存在已完成任务", batch, "任务一键领取")
    # 里程碑独立于任务进度。已达标、无绿色勾且宝箱旁有提示才尝试点击。
    labels = in_region(boxes, frame, 0.11, 0.94, 0.72, 1)
    thresholds = sorted((b for b in labels if b.name.isdecimal()), key=cx)
    if not thresholds:
        return None
    h = frame.shape[0]
    for label in thresholds:
        x, y = cx(label), cy(label) - 0.085 * h
        if (
            int(label.name) <= points
            and not marker(frame, x, y, "green")
            and marker(frame, x + 0.03 * h, y - 0.027 * h, "red")
        ):
            side = round(0.044 * h)
            return Rewards(
                f"{points}分，{label.name}档有提示",
                Box(round(x - side / 2), round(y - side / 2), side, side),
                f"积分/{label.name}",
            )
    remaining = min((int(b.name) - points for b in thresholds if int(b.name) > points), default=None)
    status = f"{points}分" + (f"，下一档还差{remaining}分" if remaining else "")
    if not rows:
        return None
    return Rewards(status, rows=tuple(rows))


def stage_rewards(boxes, frame):
    """三星通关与三星奖励领取是两个状态，只有奖励弹窗才能处理。"""
    if not find(in_region(boxes, frame, 0.35, 0.1, 0.65, 0.28), "关卡奖励"):
        return None
    rows = in_region(boxes, frame, 0.33, 0.26, 0.57, 0.75)
    stars = [b for b in rows if re.fullmatch(r"\d+星通关模拟习练.*", b.name)]
    if not stars:
        return None
    right = in_region(boxes, frame, 0.70, 0.24, 0.83, 0.8)
    all_button = find(in_region(boxes, frame, 0.24, 0.6, 0.84, 0.82), ALL)
    claimed = 0
    for star in stars:
        if marker(frame, frame.shape[1] * 0.766, cy(star), "green"):
            claimed += 1
            continue
        button = find([b for b in right if abs(cy(b) - cy(star)) < 0.04 * frame.shape[0]], CLAIM)
        if button:
            if all_button:
                return Rewards("关卡奖励可领", all_button, "关卡一键领取")
            return Rewards(star.name, button, star.name)
    if claimed == len(stars):
        return Rewards(f"已识别{claimed}档已领取")
    return None


class EventPanel(BaseGfTask):
    """活动任务共用的导航、弹窗验证和有限滚动。"""

    def text_frame(self):
        frame = self.frame
        return self.ocr(frame=frame, threshold=0.8), frame

    def open_event(self, title):
        menu = self.ocr(0.03, 0.18, 0.226, 0.82)
        if not find(menu, "新手") or not find(menu, "活动"):
            raise RuntimeError("请从游戏活动列表开始")
        # 优先检查当前位置，找不到才回顶。复用日常补给侧栏的前台滚轮与 ADB 手势。
        for page in range(20):
            if page:
                DailyActivityMixin._scroll_supply_menu(self, 30 if page == 1 else -3)
            menu = self.ocr(0.03, 0.18, 0.226, 0.82)
            if not find(menu, "新手") or not find(menu, "活动"):
                break
            row = find(menu, title)
            if row:
                flagged = marker(self.frame, 0.209 * self.width, cy(row), "red")
                self.log_info(f"{title}：{'有活动提示' if flagged else '未识别到活动提示'}")
                self.click(row, after_sleep=0.6)
                if self.wait_ocr(
                    0.25, 0.18, 1, 0.81, match=re.compile(f"^{title}$"), time_out=5, raise_if_not_found=False
                ):
                    return
                break
        raise RuntimeError(f"未确认活动正文：{title}")

    def enter_detail(self):
        go = find(self.ocr(0.62, 0.64, 0.94, 0.81), "前往")
        if not go:
            raise RuntimeError("未找到活动详情入口")
        self.click(go, after_sleep=1)

    def dismiss_reward(self):
        def close():
            boxes, frame = self.text_frame()
            if blocked(boxes):
                return None
            bottom = in_region(boxes, frame, 0, 0.50, 1, 1)
            prompt = find(bottom, "|".join(pop_ups[:3]))
            if prompt:
                return prompt
            if find(boxes, "获得奖励|奖励获得|恭喜获得|获得道具"):
                return find(bottom, "确认|确定|关闭")
            return None

        button = self.wait_until(close, time_out=6)
        if not button:
            raise RuntimeError("未识别到奖励弹窗，领取结果待核查")
        self.click(button, after_sleep=0.6)

    def collect(self, recognize, scroll_at=None):
        claimed = set()
        previous = None
        pages = 0
        for _ in range(40):

            def inspect():
                boxes, frame = self.text_frame()
                if blocked(boxes) or any(b.name in pop_ups for b in boxes):
                    return None
                return recognize(boxes, frame)

            state = self.wait_until(inspect, time_out=5, settle_time=0.2)
            if state is None:
                raise RuntimeError("活动页或领取结果无法确认，待核查")
            self.log_info(state.status)
            if state.button:
                if not state.key or state.key in claimed:
                    raise RuntimeError("领取后相同奖励仍可见，停止重复领取")
                self.click(state.button, after_sleep=0.4)
                self.dismiss_reward()
                claimed.add(state.key)
                previous = None
                continue
            if not scroll_at or not state.rows or previous == state.rows:
                self.info_set("领取结果", f"{state.status}，已确认 {len(claimed)} 次领奖弹窗")
                return
            if pages >= 24:
                break
            previous = state.rows
            pages += 1
            self.scroll_relative(*scroll_at, -3)
            self.sleep(0.6)
        raise RuntimeError("达到活动检查上限，剩余条目待核查")


class EventRewardTask(EventPanel):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "限时活动领奖"
        self.description = "从活动列表检查签到或召集令。习练奖励从关卡奖励弹窗开始"
        self.support_schedule_task = False
        self.default_config.update({"领奖活动": "回响计划"})
        self.config_type.update(
            {"领奖活动": {"type": "drop_down", "options": ["回响计划", "前线召集令", "模拟习练关卡奖励"]}}
        )

    def run(self):
        title = self.config.get("领奖活动")
        if title == "模拟习练关卡奖励":
            self.collect(stage_rewards)
        elif title == "回响计划":
            self.open_event(title)
            self.collect(echo, (0.72, 0.5))
        elif title == "前线召集令":
            self.open_event(title)
            self.enter_detail()
            self.collect(summon, (0.35, 0.45))
        else:
            raise ValueError("未知领奖活动")
