"""模拟习练单关。部署、手动回合和两页结算分别验证，避免切换已经开启的自动战斗。"""

import re
import unicodedata

import cv2
import numpy as np
from ok import Box

from src.tasks.DeploymentTask import DeploymentTask, orange, replacements, single


def three_bars(frame, row):
    """III 偶尔整体漏读，要求文字末尾确实有三条等高、等间距的独立竖线。"""
    scale = frame.shape[0] / 720
    y = row.y + row.height // 2
    crop = frame[y - round(13 * scale) : y + round(13 * scale), row.x + round(68 * scale) : row.x + round(101 * scale)]
    if not crop.size:
        return False
    gray = cv2.cvtColor(cv2.resize(crop, (33, 26)), cv2.COLOR_BGR2GRAY)
    mask = gray < 110 if np.median(gray) > 140 else gray > 120
    contours = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]
    bars = sorted((x, y) for x, y, w, h in map(cv2.boundingRect, contours) if 1 <= w <= 4 and 10 <= h <= 16 and x > 0)
    return (
        len(bars) == 3
        and max(y for _, y in bars) - min(y for _, y in bars) <= 2
        and all(4 <= bars[i + 1][0] - bars[i][0] <= 6 for i in range(2))
    )


def stage_row(boxes, stage, frame):
    """完整匹配罗马数字，不能把 IV 中的 V 或其它行的装饰当作关卡。"""
    label = "模拟习练" + stage
    matches = []
    for box in boxes:
        name = unicodedata.normalize("NFKC", re.sub(r"\s+", "", box.name))
        if name == label or (stage == "III" and name in ("模拟习练", "模拟习练川") and three_bars(frame, box)):
            matches.append(box)
    return matches[0] if len(matches) == 1 else None


def manual_button(frame):
    """在战斗工具栏定位白色双向箭头，排除旁边的倍速按钮和已激活的黄色按钮。"""
    h, w = frame.shape[:2]
    scale = h / 720
    bar = cv2.resize(frame[: round(h * 0.115), round(w * 0.72) :], None, fx=1 / scale, fy=1 / scale)
    mask = cv2.inRange(bar, (155, 155, 155), (255, 255, 255))
    shape = np.zeros((20, 28), np.uint8)
    for points in (
        [(4, 9), (4, 4), (22, 4), (22, 6), (25, 4), (22, 1)],
        [(23, 10), (23, 15), (5, 15), (5, 13), (2, 15), (5, 18)],
    ):
        cv2.polylines(shape, [np.array(points, np.int32)], False, 255, 2)
    if mask.shape[0] < 20 or mask.shape[1] < 28:
        return None
    scores = cv2.matchTemplate(mask, shape, cv2.TM_CCOEFF_NORMED)
    _, score, _, (x, y) = cv2.minMaxLoc(scores)
    if score < 0.67:
        return None
    return Box(round(w * 0.72 + x * scale), round(y * scale), round(28 * scale), round(20 * scale), name="自动战斗")


def selected(frame, row):
    w = frame.shape[1]
    area = frame[row.y : row.y + row.height, max(0, row.x - round(w * 0.03)) : row.x]
    return bool(
        area.size
        and np.any(np.count_nonzero(orange(area), axis=0) > row.height * 0.7)
        and np.median(frame[row.y : row.y + row.height, row.x : row.x + row.width]) > 145
    )


class SimulationTask(DeploymentTask):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "模拟习练"
        self.description = "从模拟习练关卡列表挑战一关，替换表留空时使用现有满编队伍"
        self.default_config.update({"习练关卡": "III"})
        self.config_type.update({"习练关卡": {"type": "drop_down", "options": ["III", "IV", "V"]}})
        self.config_description.update({"人形替换表": "预设名=自有名，多组用逗号分隔。留空保留全队，检查后开始作战"})

    def stage_page(self, stage):
        frame = self.frame
        if not single(self.ocr(0.02, 0.04, 0.23, 0.19, frame=frame), "模拟习练"):
            return None
        if not single(self.ocr(0.72, 0.22, 1, 0.46, frame=frame), "挑战目标"):
            return None
        row = stage_row(self.ocr(0.012, 0.185, 0.192, 0.81, frame=frame, threshold=0.78), stage, frame)
        if not row:
            return None
        go = single(self.ocr(0.75, 0.84, 1, 1, frame=frame), "前往挑战")
        return row, selected(frame, row), go

    def choose_stage(self, stage):
        page = self.wait_until(lambda: self.stage_page(stage), time_out=6)
        if not page:
            raise RuntimeError("未确认模拟习练目标关卡，请从列表开始")
        if not page[1]:
            row = page[0]
            # 点击标题右侧的行内空白，避免鼠标挡住罗马数字。
            self.click(row.x + row.width + round(self.width * 0.015), row.y + row.height // 2, after_sleep=0.5)

        def ready():
            page = self.stage_page(stage)
            return page and page[1] and page[2]

        button = self.wait_until(ready, time_out=5, settle_time=0.2)
        if not button:
            raise RuntimeError("未核实关卡选中状态或前往挑战按钮")
        self.click(button)

    def battle_page(self):
        frame = self.frame
        header = self.ocr(0.66, 0.05, 1, 0.26, frame=frame)
        if single(header, "任务失败|战斗失败|挑战失败"):
            raise RuntimeError("模拟习练挑战失败")
        if any("模拟习练" in b.name for b in header):
            if single(self.ocr(0, 0.81, 0.23, 1, frame=frame), "伤害统计"):
                confirm = single(self.ocr(0.68, 0.8, 1, 1, frame=frame), "确认")
                return ("确认", confirm) if confirm else None
            title = single(header, "任务完成")
            if title and any("Lv" in b.name for b in self.ocr(0.68, 0.27, 1, 0.86, frame=frame)):
                return "继续", title
            return None
        right = self.ocr(0.65, 0.7, 1, 1, frame=frame)
        if single(right, "行动结束") and any("回合" in b.name for b in self.ocr(0, 0, 0.3, 0.23, frame=frame)):
            button = manual_button(frame)
            if button:
                return "自动", button
        return None

    def finish_battle(self, stage):
        # 每种按钮只点击一次，首轮被动直接完成时不需要出现手动回合。
        seen = set()

        def next_step():
            result = self.battle_page()
            if result and result[0] not in seen and ("继续" not in seen or result[0] == "确认"):
                return result
            return None

        for _ in range(3):
            step = self.wait_until(next_step, time_out=30 if "继续" in seen else 300)
            if not step:
                raise RuntimeError("模拟习练未确认下一战斗或结算状态")
            action, box = step
            self.click(box, after_sleep=0.6)
            seen.add(action)
            if action == "确认":
                break

        def returned():
            page = self.stage_page(stage)
            return page and page[1]

        if not self.wait_until(returned, time_out=90, settle_time=0.2):
            raise RuntimeError("未确认返回模拟习练关卡列表")
        self.log_info(f"模拟习练 {stage} 已结算并返回列表")

    def run(self):
        stage = self.config.get("习练关卡")
        if stage not in ("III", "IV", "V"):
            raise ValueError("请选择模拟习练关卡")
        plan = replacements(self.config.get("人形替换表", ""))
        self.choose_stage(stage)
        if not self.wait_until(self.read_deployment, time_out=120, settle_time=0.6):
            raise RuntimeError("等待模拟习练部署页超时")
        team = self.prepare_team(plan)
        self.click(team.start)
        self.finish_battle(stage)
