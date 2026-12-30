"""只在部署页操作。先盘点预设人形和可见的自有候选，再按名称逐格替换。"""

import re
from dataclasses import dataclass

import cv2
import numpy as np
from ok import Box

from src.core.BaseGfTask import BaseGfTask


def replacements(value):
    """同名替换合法，同一预设或自有人形不能重复使用。"""
    result = {}
    for item in re.split("[,，]", value.strip()) if value.strip() else ():
        parts = [v.strip() for v in item.split("=")]
        if len(parts) != 2 or not all(parts) or parts[0] in result or parts[1] in result.values():
            raise ValueError("请按 预设名=自有名 填写，多个替换用逗号分隔，姓名不能重复")
        result[parts[0]] = parts[1]
    return result


def occupied_slots(frame):
    """根据地图上白边深底的编号框定位，实际点位在框下方的人形上。"""
    h, w = frame.shape[:2]
    scale = h / 720
    image = cv2.resize(frame, (round(w / scale), 720))
    white = cv2.inRange(image, (130, 130, 130), (255, 255, 255))
    points = []
    contours = cv2.findContours(white, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)[0]
    edges = cv2.Canny(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), 60, 125)
    for contour in (*contours, *cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)[0]):
        x, y, width, height = cv2.boundingRect(contour)
        if not (15 <= width <= 20 and 15 <= height <= 21 and 0.07 * w / scale < x < 0.74 * w / scale and 100 < y < 535):
            continue
        if cv2.contourArea(contour) < width * height * 0.73:
            continue
        if cv2.countNonZero(white[y - 1 : y + 18, x - 1 : x + 18]) < 43:
            continue
        inner = white[y + 3 : y + 14, x + 3 : x + 14]
        if not (4 <= cv2.countNonZero(inner) <= 45 and np.median(image[y + 3 : y + 14, x + 3 : x + 14]) < 115):
            continue
        p = (round((x + 9) * scale), round((y + 60) * scale))
        if not any(abs(px - p[0]) < 5 * scale and abs(py - p[1]) < 5 * scale for px, py in points):
            points.append(p)
    return sorted(points, key=lambda point: (point[1], point[0]))


@dataclass
class Deployment:
    count: int
    capacity: int
    start: Box
    action: Box | None
    name: str
    preset: bool
    level: str


def single(boxes, pattern):
    matches = [box for box in boxes if re.fullmatch(pattern, box.name)]
    return matches[0] if len(matches) == 1 else None


def orange(image):
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    return cv2.inRange(hsv, (4, 110, 165), (24, 255, 255))


class DeploymentTask(BaseGfTask):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "预设编队替换"
        self.description = "从满编部署页开始，逐格检查并替换指定的预设人形，完成后停在部署页"
        self.support_schedule_task = False
        self.default_config.update({"人形替换表": ""})
        self.config_description.update(
            {"人形替换表": "预设名=自有名，多组用逗号分隔。留空仅检查，候选须在我的人形当前页可见"}
        )

    def read_deployment(self):
        frame = self.frame
        top = self.ocr(0.33, 0, 1, 0.1, frame=frame, threshold=0.8)
        mine = single(top, "我的人形")
        counts = re.findall(
            r"(?<!\d)(\d+)/(\d+)(?!\d)", "".join(b.name for b in top if b.x < self.width * 0.6).replace(" ", "")
        )
        if not mine or not single(top, "部署人形") or len(counts) != 1:
            return None
        # 「好友助战」激活时同样能看到「我的人形」，检查文字下面的橙色选中线。
        strip = frame[mine.y : mine.y + mine.height * 2, mine.x : mine.x + mine.width]
        if not np.any(np.count_nonzero(orange(strip), axis=1) > mine.width * 0.6):
            return None
        bottom = self.ocr(0.35, 0.84, 1, 1, frame=frame, threshold=0.82)
        start = single(bottom, "作战开始")
        if not start:
            return None
        action = single(bottom, "撤回人形|部署人形|编入队伍")
        details = self.ocr(0, 0.80, 0.245, 0.89, frame=frame, threshold=0.8)
        name = single([b for b in details if self.width * 0.095 < b.x < self.width * 0.18], r".+")
        level = single(details, r"Lv\.?\s*\d+")
        count, capacity = map(int, counts[0])
        return Deployment(
            count,
            capacity,
            start,
            action,
            name.name if name else "",
            bool(single(details, "预设|试用")),
            level.name if level else "",
        )

    def checked(self, expected, action="", name="", preset=None):
        def matches():
            state = self.read_deployment()
            if not state or (state.count, state.capacity) != expected:
                return None
            if action and (not state.name or not state.level or not state.action or state.action.name != action):
                return None
            if (name and state.name != name) or (preset is not None and state.preset != preset):
                return None
            return state

        result = self.wait_until(matches, time_out=6, settle_time=0.15)
        if not result:
            raise RuntimeError(f"部署状态待核查：未确认 {expected} {action} {name}，停止操作")
        return result

    def slots(self, count):
        points = occupied_slots(self.frame)
        if len(points) != count:
            raise RuntimeError("地图编号框与部署人数不一致，请展开我的人形并保持默认视角")
        return points

    def select_slot(self, point, size, name=""):
        current = [p for p in self.slots(size) if np.hypot(p[0] - point[0], p[1] - point[1]) < self.height * 0.012]
        if len(current) != 1:
            raise RuntimeError("部署格位置发生变化，停止操作")
        self.click(*current[0], after_sleep=0.35)
        return self.checked((size, size), "撤回人形", name, True if name else None)

    def visible_candidates(self):
        """从效能数字向上定位头像，排除勾选过的卡片和预设卡。"""
        frame = self.frame
        cards = self.ocr(0.76, 0.13, 1, 0.82, frame=frame, threshold=0.8)
        scale = self.height / 720
        for score in cards:
            if not re.fullmatch(r"\d{3,6}", score.name):
                continue
            x, y = score.x + score.width // 2, score.y + score.height // 2
            if any(
                "预设" in b.name and abs(b.x + b.width / 2 - x) < 40 * scale and 0 < y - b.y < 48 * scale for b in cards
            ):
                continue
            # 取勾选框内部，不能把当前候选的橙色外框当成已上阵。
            check = frame[round(y - 87 * scale) : round(y - 73 * scale), round(x + 22 * scale) : round(x + 34 * scale)]
            if check.size and np.mean(orange(check) > 0) < 0.2:
                yield x, round(y - 50 * scale)

    def preview(self, expected, action, target):
        for point in self.visible_candidates():
            self.click(*point, after_sleep=0.3)
            state = self.checked(expected, action, preset=False)
            if state.name == target:
                return state
        raise RuntimeError(f"未在当前页确认可部署的自有人形 {target}，停止操作")

    def prepare_team(self, plan):
        state = self.wait_until(self.read_deployment, time_out=15, settle_time=0.3)
        if not state or not state.capacity or state.count != state.capacity:
            raise RuntimeError("请在满编部署页打开我的人形")
        size = state.capacity
        roster = {}
        for point in self.slots(size):
            member = self.select_slot(point, size)
            if member.name in roster:
                raise RuntimeError("部署人形重复，无法区分选中的格子")
            roster[member.name] = (point, member.preset)
            self.log_info(f"{'预设' if member.preset else '自有'} {member.name} {member.level}")
        candidates = {}
        for source, target in plan.items():
            if source not in roster or not roster[source][1] or (target in roster and target != source):
                raise RuntimeError(f"预设人形未确认或替补已在队中：{source} → {target}")
            candidates[target] = self.preview((size, size), "编入队伍", target).level
        for source, target in plan.items():
            point = roster[source][0]
            selected = self.select_slot(point, size, source)
            self.click(selected.action, after_sleep=0.4)
            empty = (size - 1, size)
            self.checked(empty)
            # 撤回后头像排序会改变，重新按名字选取，不能复用之前的卡片位置。
            candidate = self.preview(empty, "部署人形", target)
            if candidate.level != candidates[target]:
                raise RuntimeError("候选等级与撤回前不一致，停止部署")
            self.click(candidate.action, after_sleep=0.6)
            self.checked((size, size), "撤回人形", target, False)
            self.slots(size)
            self.log_info(f"已替换 {source} → {target}")
        return self.checked((size, size))

    def run(self):
        self.prepare_team(replacements(self.config.get("人形替换表", "")))
