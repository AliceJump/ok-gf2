"""巧思茶歇。区分已完成次数、已领取的蛋糕、助力进度与半夏券。"""

import re
from dataclasses import dataclass

import cv2
from ok import Box

from src.tasks.EventRewardTask import ALL, CLAIM, EventPanel, Rewards, cx, cy, find, in_region


def cake_tasks(boxes, frame):
    if not find(boxes, "获取蛋糕") or not find(boxes, "进度将于任务刷新后重置"):
        return None
    h, w = frame.shape[:2]
    rows = []
    pending = []
    for box in boxes:
        done = re.fullmatch(r"已完成\s*(\d+)/(\d+)", box.name)
        if not done or not 0.33 * w < cx(box) < 0.6 * w:
            continue
        headings = [b for b in boxes if 0.06 * h < cy(box) - cy(b) < 0.12 * h]
        title = find([b for b in headings if 0.33 * w < cx(b) < 0.61 * w], r".+")
        claimed = find(headings, r"蛋糕领取情况[：:]\d+/\d+")
        if not title or not claimed:
            continue
        current, total = map(int, done.groups())
        got, limit = map(int, re.findall(r"\d+", claimed.name))
        if not (0 <= current <= total and 0 <= got <= limit and total and limit):
            return None
        rows.append(f"{title.name} {current}/{total}，蛋糕已领 {got}/{limit}")
        # 同一任务可分次达成。只在已完成比例高于已领取比例时查找按钮。
        if current * limit > got * total:
            pending.append(title.name)
            actions = [b for b in boxes if cx(b) > 0.86 * w and abs(cy(b) - cy(box)) < 0.065 * h]
            button = find(actions, CLAIM)
            if button:
                return Rewards(rows[-1], button, title.name)
    if not rows:
        return None
    summary = "，".join(rows)
    if pending:
        batch = find(in_region(boxes, frame, 0.33, 0.61, 1, 1), ALL)
        if batch:
            return Rewards(summary, batch, "蛋糕一键领取")
        return None
    return Rewards(summary)


@dataclass
class Doll:
    name: str
    level: int
    progress: str
    gift: Box


def gift_icon(frame, heading):
    """定位美味等级条右端的圆形金色礼盒。"""
    h, w = frame.shape[:2]
    mask = cv2.inRange(cv2.cvtColor(frame, cv2.COLOR_BGR2HSV), (13, 81, 190), (30, 255, 255))
    gifts = []
    for contour in cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
        x, y, width, height = cv2.boundingRect(contour)
        if (
            x > 0.83 * w
            and abs(y + height / 2 - cy(heading)) < 0.025 * h
            and 0.038 * h < width < 0.075 * h
            and 0.038 * h < height < 0.075 * h
        ):
            gifts.append(Box(x, y, width, height, name="美味等级奖励"))
    return gifts[0] if len(gifts) == 1 else None


def doll_details(boxes, frame):
    header = find(boxes, "美味等级")
    name = find(in_region(boxes, frame, 0.66, 0.09, 0.84, 0.18), r".+")
    line = in_region(boxes, frame, 0.65, 0.446, 0.97, 0.51)
    level = find(line, r"[◆♦·]?L[vy]\.?\d+")
    if not name or not header or not level or not find(boxes, "查看完整排行"):
        return None
    gift = gift_icon(frame, header)
    if not gift:
        return None
    progress = find(line, r"\d+/\d+")
    if find(line, "Max|MAX|max") and find(boxes, "当前人形已满级"):
        status = "满级"
    elif progress and find(boxes, "为她助力"):
        current, total = map(int, progress.name.split("/"))
        if current >= total:
            return None
        status = progress.name
    else:
        return None
    return Doll(name.name, int(re.search(r"\d+", level.name)[0]), status, gift)


def level_rewards(boxes, frame, doll):
    if not find(boxes, "美味等级满级奖励") or not find(
        in_region(boxes, frame, 0.66, 0.09, 0.84, 0.18), re.escape(doll.name)
    ):
        return None
    left = in_region(boxes, frame, 0.22, 0.255, 0.42, 0.795)
    right = in_region(boxes, frame, 0.63, 0.255, 0.77, 0.795)
    rows = []
    for label in left:
        match = re.fullmatch(r"美味等级L[vy]\.?(\d+)", label.name)
        if not match:
            continue
        level = int(match[1])
        row = [b for b in right if abs(cy(b) - cy(label)) < 0.035 * frame.shape[0]]
        rows.append((level, round(cy(label) / frame.shape[0] * 100)))
        # Lv.N 满级奖励需填满该级进度。人形刚到 N 级时本级仍然未完成。
        if level > doll.level or (level == doll.level and doll.progress != "满级") or find(row, "未完成|已领取"):
            continue
        button = find(row, CLAIM)
        if button:
            return Rewards(f"{doll.name} 等级 {level} 奖励", button, str(level))
    if rows:
        # 列表按等级升序，看到当前等级后无需继续查未解锁的行。
        more = max(n for n, _ in rows) < doll.level
        return Rewards(f"{doll.name} 已检查当前等级奖励页", rows=tuple(rows) if more else ())
    return None


class TeaTask(EventPanel):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "巧思茶歇"
        self.description = "从活动列表或茶歇主页开始，领取可领蛋糕和等级奖励，核对人形进度与余额"
        self.support_schedule_task = False
        self.default_config.update({"定位助力人形": ""})
        self.config_description.update(
            {"定位助力人形": "可填未满级人形全名，检查后停在其详情页。赠送和网页抽奖需手动完成"}
        )

    def overview(self):
        frame = self.frame
        buttons = self.ocr(0.40, 0.793, 0.89, 0.919, frame=frame)
        summary = find(buttons, "获取汇总")
        if summary and find(buttons, "额外奖励"):
            return summary
        return None

    def balance(self):
        frame = self.frame
        h, w = frame.shape[:2]
        # 单个浅色数字在整帧 OCR 中容易漏检，放大反色后单独识别。
        crop = frame[round(h * 0.025) : round(h * 0.065), round(w * 0.936) : round(w * 0.989)]
        white = cv2.inRange(crop, (168, 168, 168), (255, 255, 255))
        enlarged = cv2.resize(255 - white, None, fx=4, fy=4)
        cakes = find(self.ocr(frame=cv2.cvtColor(enlarged, cv2.COLOR_GRAY2BGR), threshold=0.9), r"\d+")
        tickets = find(self.ocr(0.74, 0.756, 0.83, 0.809, frame=frame, threshold=0.88), r"\d+")
        self.info_set(
            "活动余额", f"蛋糕 {cakes.name if cakes else '待核查'}，半夏券 {tickets.name if tickets else '待核查'}"
        )

    def cards(self):
        levels = self.ocr(0.42, 0.22, 0.86, 0.73, threshold=0.82)
        return sorted(
            [b for b in levels if re.fullmatch(r"L[vy]\.?\d+", b.name)],
            key=lambda b: (round(cy(b) / self.height * 10), cx(b)),
        )

    def detail(self, card):
        self.click(round(cx(card)), round(cy(card) - 0.105 * self.height), after_sleep=0.5)
        doll = self.wait_until(lambda: doll_details(*self.text_frame()), time_out=5)
        if not doll:
            raise RuntimeError("未确认人形、美味等级与进度")
        return doll

    def return_to_cards(self):
        self.back(after_sleep=0.5)
        if not self.wait_until(self.overview, time_out=5):
            raise RuntimeError("未确认已返回巧思茶歇主页")

    def returned_to_doll(self, name):
        # 关闭礼盒后光标可能遮挡进度分数，使用未被遮挡的姓名和标题确认。
        boxes, frame = self.text_frame()
        return (
            not find(boxes, "美味等级满级奖励")
            and find(boxes, "美味等级")
            and find(in_region(boxes, frame, 0.66, 0.09, 0.84, 0.18), re.escape(name))
        )

    def run(self):
        if not self.overview():
            self.open_event("巧思茶歇")
            self.enter_detail()
        summary = self.wait_until(self.overview, time_out=6)
        if not summary:
            raise RuntimeError("未确认巧思茶歇主页")
        self.click(summary, after_sleep=0.5)
        self.collect(cake_tasks)
        self.return_to_cards()
        cards = self.cards()
        if not cards:
            raise RuntimeError("未找到美味等级卡片")
        seen = set()
        target = self.config.get("定位助力人形", "").strip()
        index = None
        for i, card in enumerate(cards):
            doll = self.detail(card)
            if doll.name in seen:
                raise RuntimeError("重复选中同一人形，停止检查")
            seen.add(doll.name)
            self.log_info(f"{doll.name} Lv.{doll.level} {doll.progress}")
            if doll.name == target and doll.progress != "满级":
                index = i
            self.click(doll.gift, after_sleep=0.4)
            self.collect(lambda boxes, frame, doll=doll: level_rewards(boxes, frame, doll), (0.52, 0.5))
            self.back(after_sleep=0.5)
            if not self.wait_until(lambda name=doll.name: self.returned_to_doll(name), time_out=5):
                raise RuntimeError("未确认等级奖励弹窗关闭")
            self.return_to_cards()
        self.balance()
        if target:
            fresh = self.cards()
            if index is None or len(fresh) != len(cards):
                raise RuntimeError("未找到指定的未满级人形或卡片数量变化")
            current = self.detail(fresh[index])
            if current.name != target or current.progress == "满级":
                raise RuntimeError("人形或进度已变化，请重新核对")
            self.info_set("待助力", f"{current.name} Lv.{current.level} {current.progress}")
